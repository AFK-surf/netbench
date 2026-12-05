defmodule KvCluster do
  import Bitwise

  @fnv32_init 2_166_136_261
  @fnv32_prime 16_777_619
  @fnv64_init 14_695_981_039_346_656_037
  @fnv64_prime 1_099_511_628_211
  @mask56 0x00FFFFFFFFFFFFFF

  def main(raw_args) do
    if :ets.whereis(:ac_tab) == :undefined do
      :ets.new(:ac_tab, [:named_table, :public, :set])
    end

    args = Enum.map(raw_args, &to_bin/1)

    case args do
      ["shard", port_s, workers_s, ready] ->
        run_shard(:erlang.binary_to_integer(port_s), :erlang.binary_to_integer(workers_s), ready)

      ["coord", port_s, workers_s, ready, s0, s1, s2] ->
        run_coord(
          :erlang.binary_to_integer(port_s),
          :erlang.binary_to_integer(workers_s),
          ready,
          {
            :erlang.binary_to_integer(s0),
            :erlang.binary_to_integer(s1),
            :erlang.binary_to_integer(s2)
          }
        )

      _ ->
        :erlang.halt(2)
    end
  end

  defp to_bin(x) when is_binary(x), do: x
  defp to_bin(x) when is_list(x), do: :erlang.list_to_binary(x)

  defp write_ready(""), do: :ok
  defp write_ready(path), do: :prim_file.write_file(path, "READY\n")

  def fnv1a32(bin), do: fnv32_loop(bin, @fnv32_init)
  defp fnv32_loop(<<>>, h), do: h

  defp fnv32_loop(<<b, rest::binary>>, h) do
    fnv32_loop(rest, bxor(h, b) * @fnv32_prime &&& 0xFFFFFFFF)
  end

  def fnv1a64(bin), do: fnv64_loop(bin, @fnv64_init) &&& @mask56
  defp fnv64_loop(<<>>, h), do: h

  defp fnv64_loop(<<b, rest::binary>>, h) do
    fnv64_loop(rest, bxor(h, b) * @fnv64_prime &&& 0xFFFFFFFFFFFFFFFF)
  end

  defp hex14(n) do
    s = :erlang.integer_to_binary(n, 16)
    low = ascii_lower(s)
    pad = 14 - byte_size(low)
    if pad > 0, do: :binary.copy("0", pad) <> low, else: low
  end

  defp ascii_lower(bin), do: for(<<c <- bin>>, into: <<>>, do: <<if(c >= ?A and c <= ?Z, do: c + 32, else: c)>>)

  # ---------------- Shard Node ----------------

  defp run_shard(port, workers, ready) do
    tab = :ets.new(:kv_store, [:set, :public, {:read_concurrency, true}, {:write_concurrency, true}])

    opts = [
      :inet,
      :binary,
      {:active, false},
      {:reuseaddr, true},
      {:nodelay, true},
      {:backlog, 1024},
      {:packet, :line},
      {:recbuf, 65536},
      {:sndbuf, 65536}
    ]

    {:ok, l} = :gen_tcp.listen(port, opts)
    write_ready(ready)

    for _ <- 1..max(1, workers) do
      spawn(fn -> shard_accept_loop(l, tab) end)
    end

    receive do
      :never -> :ok
    end
  end

  defp shard_accept_loop(l, tab) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        pid = spawn(fn -> shard_conn_loop(sock, tab) end)
        :ok = :gen_tcp.controlling_process(sock, pid)
        send(pid, :go)
        shard_accept_loop(l, tab)

      {:error, _} ->
        :ok
    end
  end

  defp shard_conn_loop(sock, tab) do
    receive do
      :go -> :ok
    end

    :inet.setopts(sock, [{:active, :once}])
    shard_recv_loop(sock, tab)
  end

  defp shard_recv_loop(sock, tab) do
    receive do
      {:tcp, ^sock, raw} ->
        line = trim_nl(raw)
        handle_shard_line(sock, tab, line)
        :inet.setopts(sock, [{:active, :once}])
        shard_recv_loop(sock, tab)

      {:tcp_closed, ^sock} ->
        :ok

      {:tcp_error, ^sock, _} ->
        :ok
    end
  end

  defp handle_shard_line(sock, tab, <<"G ", rest::binary>>) do
    case :binary.split(rest, " ") do
      [rid, key] ->
        case :ets.lookup(tab, key) do
          [{^key, val}] -> :gen_tcp.send(sock, ["V ", rid, " ", val, "\n"])
          [] -> :gen_tcp.send(sock, ["N ", rid, "\n"])
        end

      _ ->
        :ok
    end
  end

  defp handle_shard_line(sock, tab, <<"P ", rest::binary>>) do
    case :binary.split(rest, " ") do
      [rid, rest2] ->
        case :binary.split(rest2, " ") do
          [key, val] ->
            :ets.insert(tab, {key, val})
            :gen_tcp.send(sock, ["O ", rid, "\n"])

          _ ->
            :ok
        end

      _ ->
        :ok
    end
  end

  defp handle_shard_line(sock, tab, <<"D ", rid::binary>>) do
    {cnt, x} =
      :ets.foldl(
        fn {k, v}, {c, acc} -> {c + 1, bxor(acc, fnv1a64(<<k::binary, "=", v::binary>>))} end,
        {0, 0},
        tab
      )

    :gen_tcp.send(sock, ["R ", rid, " ", :erlang.integer_to_binary(cnt), " ", hex14(x), "\n"])
  end

  defp handle_shard_line(sock, _tab, <<"Q ", rid::binary>>) do
    :gen_tcp.send(sock, ["B ", rid, "\n"])
    :gen_tcp.close(sock)
    :erlang.halt(0)
  end

  defp handle_shard_line(_sock, _tab, _), do: :ok

  defp trim_nl(bin) do
    sz = byte_size(bin)

    cond do
      sz >= 2 and :binary.part(bin, sz - 2, 2) == "\r\n" -> :binary.part(bin, 0, sz - 2)
      sz >= 1 and :binary.at(bin, sz - 1) == ?\n -> :binary.part(bin, 0, sz - 1)
      true -> bin
    end
  end

  # ---------------- Multiplexed RPC Client Process ----------------

  defp start_rpc_pool(port, n) do
    pids = for _ <- 1..n, do: start_rpc_conn(port)
    :erlang.list_to_tuple(pids)
  end

  defp start_rpc_conn(port) do
    parent = self()

    pid =
      spawn(fn ->
        {:ok, sock} =
          :gen_tcp.connect(
            {127, 0, 0, 1},
            port,
            [:inet, :binary, {:active, true}, {:nodelay, true}, {:packet, :line}, {:recbuf, 65536}, {:sndbuf, 65536}],
            5000
          )

        send(parent, {:rpc_ready, self()})
        rpc_conn_loop(sock, 1, %{})
      end)

    receive do
      {:rpc_ready, ^pid} -> pid
    after
      5000 -> exit(:rpc_connect_timeout)
    end
  end

  defp rpc_conn_loop(sock, seq, pending) do
    receive do
      {:call, from, ref, op_tag, a1, a2} ->
        rid = seq
        rid_b = :erlang.integer_to_binary(rid)

        msg =
          case op_tag do
            :get -> ["G ", rid_b, " ", a1, "\n"]
            :put -> ["P ", rid_b, " ", a1, " ", a2, "\n"]
            :digest -> ["D ", rid_b, "\n"]
            :quit -> ["Q ", rid_b, "\n"]
          end

        :ok = :gen_tcp.send(sock, msg)
        rpc_conn_loop(sock, seq + 1, Map.put(pending, rid, {from, ref}))

      {:tcp, ^sock, raw} ->
        line = trim_nl(raw)
        rid = parse_resp_rid(line)

        case Map.pop(pending, rid) do
          {{from, ref}, next_pending} ->
            send(from, {:rpc_reply, ref, line})
            rpc_conn_loop(sock, seq, next_pending)

          {nil, next_pending} ->
            rpc_conn_loop(sock, seq, next_pending)
        end

      {:tcp_closed, ^sock} ->
        :ok
    end
  end

  defp parse_resp_rid(<<_op, " ", rest::binary>>) do
    case :binary.split(rest, " ") do
      [rid_b | _] -> :erlang.binary_to_integer(rid_b)
      _ -> 0
    end
  end

  defp parse_resp_rid(_), do: 0

  defp pool_pick(pool, idx) do
    :erlang.element(rem(idx, tuple_size(pool)) + 1, pool)
  end

  # ---------------- Coordinator Node ----------------

  defp run_coord(port, workers, ready, {s0, s1, s2}) do
    pools = {
      start_rpc_pool(s0, workers),
      start_rpc_pool(s1, workers),
      start_rpc_pool(s2, workers)
    }

    opts = [
      :inet,
      :binary,
      {:active, false},
      {:reuseaddr, true},
      {:nodelay, true},
      {:backlog, 1024},
      {:packet, :raw},
      {:recbuf, 32768},
      {:sndbuf, 32768}
    ]

    {:ok, l} = :gen_tcp.listen(port, opts)
    write_ready(ready)

    for i <- 1..max(1, workers) do
      spawn(fn -> coord_accept_loop(l, pools, i) end)
    end

    receive do
      :never -> :ok
    end
  end

  defp coord_accept_loop(l, pools, seed) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        pid = spawn(fn -> coord_client_start(sock, pools, seed) end)
        :ok = :gen_tcp.controlling_process(sock, pid)
        send(pid, :go)
        coord_accept_loop(l, pools, seed + 1)

      {:error, _} ->
        :ok
    end
  end

  defp coord_client_start(sock, pools, seed) do
    receive do
      :go -> :ok
    end

    coord_http_loop(sock, pools, seed, <<>>)
  end

  defp coord_http_loop(sock, pools, seq, buf) do
    case parse_http_req(buf) do
      :more ->
        case :gen_tcp.recv(sock, 0) do
          {:ok, data} -> coord_http_loop(sock, pools, seq, <<buf::binary, data::binary>>)
          {:error, _} -> :gen_tcp.close(sock)
        end

      {:ok, method, path, body, rest} ->
        case dispatch_http(sock, pools, seq, method, path, body) do
          :continue -> coord_http_loop(sock, pools, seq + 1, rest)
          :close -> :gen_tcp.close(sock)
        end
    end
  end

  defp parse_http_req(buf) do
    case :binary.match(buf, "\r\n\r\n") do
      :nomatch ->
        :more

      {hdr_end, 4} ->
        hdr = :binary.part(buf, 0, hdr_end)
        after_hdr = hdr_end + 4
        [req_line | headers] = :binary.split(hdr, "\r\n", [:global])
        [method, path | _] = :binary.split(req_line, " ", [:global])
        clen = find_content_length(headers)

        if byte_size(buf) < after_hdr + clen do
          :more
        else
          body = :binary.part(buf, after_hdr, clen)
          rest = :binary.part(buf, after_hdr + clen, byte_size(buf) - after_hdr - clen)
          {:ok, method, path, body, rest}
        end
    end
  end

  defp find_content_length([]), do: 0

  defp find_content_length([h | t]) do
    case h do
      <<"Content-Length:", v::binary>> -> parse_int_ws(v)
      <<"content-length:", v::binary>> -> parse_int_ws(v)
      _ -> find_content_length(t)
    end
  end

  defp parse_int_ws(<<" ", rest::binary>>), do: parse_int_ws(rest)
  defp parse_int_ws(bin), do: :erlang.binary_to_integer(bin)

  defp dispatch_http(sock, pools, seq, "GET", <<"/kv/", key::binary>>, _body) do
    sh = rem(fnv1a32(key), 3)
    pool = :erlang.element(sh + 1, pools)
    rpc = pool_pick(pool, seq)
    ref = make_ref()
    send(rpc, {:call, self(), ref, :get, key, <<>>})

    receive do
      {:rpc_reply, ^ref, <<"V ", rest::binary>>} ->
        [_, val] = :binary.split(rest, " ")

        resp = [
          "HTTP/1.1 200 OK\r\nContent-Length: ",
          :erlang.integer_to_binary(byte_size(val)),
          "\r\nConnection: keep-alive\r\n\r\n",
          val
        ]

        case :gen_tcp.send(sock, resp) do
          :ok -> :continue
          _ -> :close
        end

      {:rpc_reply, ^ref, _} ->
        :gen_tcp.send(sock, "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n")
        :continue
    end
  end

  defp dispatch_http(sock, pools, seq, "PUT", <<"/kv/", key::binary>>, body) do
    h = fnv1a32(key)
    p0 = rem(h, 3)
    p1 = rem(p0 + 1, 3)
    rpc0 = pool_pick(:erlang.element(p0 + 1, pools), seq)
    rpc1 = pool_pick(:erlang.element(p1 + 1, pools), seq)
    r0 = make_ref()
    r1 = make_ref()
    # Parallel quorum write W=2!
    send(rpc0, {:call, self(), r0, :put, key, body})
    send(rpc1, {:call, self(), r1, :put, key, body})

    receive do
      {:rpc_reply, ^r0, _} -> :ok
    end

    receive do
      {:rpc_reply, ^r1, _} -> :ok
    end

    case :gen_tcp.send(sock, "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nOK") do
      :ok -> :continue
      _ -> :close
    end
  end

  defp dispatch_http(sock, pools, seq, "GET", "/digest", _body) do
    parts =
      for i <- 0..2 do
        rpc = pool_pick(:erlang.element(i + 1, pools), seq)
        ref = make_ref()
        send(rpc, {:call, self(), ref, :digest, <<>>, <<>>})

        receive do
          {:rpc_reply, ^ref, line} ->
            [_op, _rid, cnt, hex] = :binary.split(line, " ", [:global])
            <<cnt::binary, ":", hex::binary>>
        end
      end

    [d0, d1, d2] = parts
    dbody = <<d0::binary, ",", d1::binary, ",", d2::binary>>

    :gen_tcp.send(sock, [
      "HTTP/1.1 200 OK\r\nContent-Length: ",
      :erlang.integer_to_binary(byte_size(dbody)),
      "\r\nConnection: close\r\n\r\n",
      dbody
    ])

    :close
  end

  defp dispatch_http(sock, pools, seq, "POST", "/shutdown", _body) do
    for i <- 0..2 do
      rpc = pool_pick(:erlang.element(i + 1, pools), seq)
      ref = make_ref()
      send(rpc, {:call, self(), ref, :quit, <<>>, <<>>})

      receive do
        {:rpc_reply, ^ref, _} -> :ok
      after
        1000 -> :ok
      end
    end

    :gen_tcp.send(sock, "HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nBYE")
    :gen_tcp.close(sock)
    :erlang.halt(0)
  end

  defp dispatch_http(sock, _pools, _seq, _m, _p, _b) do
    :gen_tcp.send(sock, "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n")
    :continue
  end
end
