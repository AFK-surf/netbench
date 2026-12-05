defmodule GatewayMesh do
  import Bitwise

  @fnv32_init 2_166_136_261
  @fnv32_prime 16_777_619

  def main(raw_args) do
    if :ets.whereis(:ac_tab) == :undefined do
      :ets.new(:ac_tab, [:named_table, :public, :set])
    end

    args = Enum.map(raw_args, &to_bin/1)

    case args do
      ["auth", port_s, workers_s, ready] ->
        run_auth(:erlang.binary_to_integer(port_s), :erlang.binary_to_integer(workers_s), ready)

      ["backend", port_s, workers_s, ready] ->
        run_backend(:erlang.binary_to_integer(port_s), :erlang.binary_to_integer(workers_s), ready)

      ["gateway", port_s, workers_s, ready, ap_s, b0_s, b1_s] ->
        run_gateway(
          :erlang.binary_to_integer(port_s),
          :erlang.binary_to_integer(workers_s),
          ready,
          :erlang.binary_to_integer(ap_s),
          :erlang.binary_to_integer(b0_s),
          :erlang.binary_to_integer(b1_s)
        )

      _ ->
        :erlang.halt(2)
    end
  end

  defp to_bin(x) when is_binary(x), do: x
  defp to_bin(x) when is_list(x), do: :erlang.list_to_binary(x)
  defp write_ready(""), do: :ok
  defp write_ready(path), do: :prim_file.write_file(path, "READY\n")

  defp fnv1a32(bin), do: fnv32_loop(bin, @fnv32_init)
  defp fnv32_loop(<<>>, h), do: h

  defp fnv32_loop(<<b, rest::binary>>, h) do
    fnv32_loop(rest, bxor(h, b) * @fnv32_prime &&& 0xFFFFFFFF)
  end

  defp compute_work(seed, iters) do
    h0 = bxor(seed, 0x9E3779B9) &&& 0xFFFFFFFF
    work_loop(h0, 0, iters)
  end

  defp work_loop(h, i, iters) when i >= iters, do: h

  defp work_loop(h, i, iters) do
    t = (h * 1_664_525 + 1_013_904_223) &&& 0xFFFFFFFF
    h2 = bxor(bxor(t, h >>> 13), i &&& 0xFFFFFFFF) &&& 0xFFFFFFFF
    work_loop(h2, i + 1, iters)
  end

  defp hex8(n) do
    s = :erlang.integer_to_binary(n, 16)
    low = for(<<c <- s>>, into: <<>>, do: <<if(c >= ?A and c <= ?Z, do: c + 32, else: c)>>)
    pad = 8 - byte_size(low)
    if pad > 0, do: :binary.copy("0", pad) <> low, else: low
  end

  defp trim_nl(bin) do
    sz = byte_size(bin)

    cond do
      sz >= 2 and :binary.part(bin, sz - 2, 2) == "\r\n" -> :binary.part(bin, 0, sz - 2)
      sz >= 1 and :binary.at(bin, sz - 1) == ?\n -> :binary.part(bin, 0, sz - 1)
      true -> bin
    end
  end

  # ---------------- Auth Service ----------------

  defp run_auth(port, workers, ready) do
    tab = :ets.new(:auth_cnt, [:set, :public, {:read_concurrency, true}, {:write_concurrency, true}])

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
      spawn(fn -> auth_accept_loop(l, tab) end)
    end

    receive do
      :never -> :ok
    end
  end

  defp auth_accept_loop(l, tab) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        pid = spawn(fn -> auth_conn_start(sock, tab) end)
        :ok = :gen_tcp.controlling_process(sock, pid)
        send(pid, :go)
        auth_accept_loop(l, tab)

      {:error, _} ->
        :ok
    end
  end

  defp auth_conn_start(sock, tab) do
    receive do
      :go -> :ok
    end

    :inet.setopts(sock, [{:active, :once}])
    auth_conn_loop(sock, tab)
  end

  defp auth_conn_loop(sock, tab) do
    receive do
      {:tcp, ^sock, raw} ->
        case trim_nl(raw) do
          <<"AUTH ", rest::binary>> ->
            [rid, rest2] = :binary.split(rest, " ")
            [user, tok] = :binary.split(rest2, " ")
            cnt = :ets.update_counter(tab, user, {2, 1}, {user, 0})
            sig = fnv1a32(<<user::binary, ":", tok::binary, ":secret">>)
            :gen_tcp.send(sock, ["AOK ", rid, " ", :erlang.integer_to_binary(cnt), " ", hex8(sig), "\n"])

          <<"QUIT ", rid::binary>> ->
            :gen_tcp.send(sock, ["BYE ", rid, "\n"])
            :gen_tcp.close(sock)
            :erlang.halt(0)

          _ ->
            :ok
        end

        :inet.setopts(sock, [{:active, :once}])
        auth_conn_loop(sock, tab)

      {:tcp_closed, ^sock} ->
        :ok
    end
  end

  # ---------------- Backend Compute Service ----------------

  defp run_backend(port, workers, ready) do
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
      spawn(fn -> backend_accept_loop(l) end)
    end

    receive do
      :never -> :ok
    end
  end

  defp backend_accept_loop(l) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        pid = spawn(fn -> backend_conn_start(sock) end)
        :ok = :gen_tcp.controlling_process(sock, pid)
        send(pid, :go)
        backend_accept_loop(l)

      {:error, _} ->
        :ok
    end
  end

  defp backend_conn_start(sock) do
    receive do
      :go -> :ok
    end

    writer = spawn(fn -> writer_loop(sock) end)
    :inet.setopts(sock, [{:active, true}])
    backend_conn_loop(sock, writer)
  end

  defp writer_loop(sock) do
    receive do
      {:write, msg} ->
        case :gen_tcp.send(sock, msg) do
          :ok -> writer_loop(sock)
          _ -> :ok
        end

      :stop ->
        :ok
    end
  end

  defp backend_conn_loop(sock, writer) do
    receive do
      {:tcp, ^sock, raw} ->
        case trim_nl(raw) do
          <<"WORK ", rest::binary>> ->
            [rid, r1] = :binary.split(rest, " ")
            [_kind, r2] = :binary.split(r1, " ")
            [seed_s, iters_s] = :binary.split(r2, " ")
            seed = :erlang.binary_to_integer(seed_s)
            iters = :erlang.binary_to_integer(iters_s)
            # Per-request BEAM process: preemptive reduction scheduling isolates fast from heavy requests!
            spawn(fn ->
              d = compute_work(seed, iters)
              send(writer, {:write, ["WOK ", rid, " ", :erlang.integer_to_binary(d), "\n"]})
            end)

          <<"QUIT ", rid::binary>> ->
            :gen_tcp.send(sock, ["BYE ", rid, "\n"])
            :gen_tcp.close(sock)
            :erlang.halt(0)

          _ ->
            :ok
        end

        backend_conn_loop(sock, writer)

      {:tcp_closed, ^sock} ->
        send(writer, :stop)
        :ok
    end
  end

  # ---------------- Multiplexed RPC Pool ----------------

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
      {:call, from, ref, prefix, suffix} ->
        rid = seq
        rid_b = :erlang.integer_to_binary(rid)
        :ok = :gen_tcp.send(sock, [prefix, rid_b, suffix])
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

  defp parse_resp_rid(line) do
    case :binary.split(line, " ") do
      [_op, rest] ->
        case :binary.split(rest, " ") do
          [rid_b | _] -> :erlang.binary_to_integer(rid_b)
          _ -> 0
        end

      _ ->
        0
    end
  end

  defp pool_pick(pool, idx) do
    :erlang.element(rem(idx, tuple_size(pool)) + 1, pool)
  end

  # ---------------- Gateway Node ----------------

  defp run_gateway(port, workers, ready, auth_port, b0_port, b1_port) do
    auth_pool = start_rpc_pool(auth_port, workers)
    b0_pool = start_rpc_pool(b0_port, workers)
    b1_pool = start_rpc_pool(b1_port, workers)
    pools = {auth_pool, b0_pool, b1_pool}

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
      spawn(fn -> gw_accept_loop(l, pools, i) end)
    end

    receive do
      :never -> :ok
    end
  end

  defp gw_accept_loop(l, pools, seed) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        pid = spawn(fn -> gw_client_start(sock, pools, seed) end)
        :ok = :gen_tcp.controlling_process(sock, pid)
        send(pid, :go)
        gw_accept_loop(l, pools, seed + 1)

      {:error, _} ->
        :ok
    end
  end

  defp gw_client_start(sock, pools, seed) do
    receive do
      :go -> :ok
    end

    gw_http_loop(sock, pools, seed, <<>>)
  end

  defp gw_http_loop(sock, pools, seq, buf) do
    case parse_http_req(buf) do
      :more ->
        case :gen_tcp.recv(sock, 0) do
          {:ok, data} -> gw_http_loop(sock, pools, seq, <<buf::binary, data::binary>>)
          {:error, _} -> :gen_tcp.close(sock)
        end

      {:ok, method, path, body, rest} ->
        case dispatch_gw(sock, pools, seq, method, path, body) do
          :continue -> gw_http_loop(sock, pools, seq + 1, rest)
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

  defp dispatch_gw(sock, {auth_pool, b0_pool, b1_pool}, seq, "POST", "/api/v1/query", body) do
    %{"user" => user, "token" => token, "kind" => kind, "seed" => seed, "iters" => iters} = :json.decode(body)

    auth_rpc = pool_pick(auth_pool, seq)
    b_pool = if rem(seed, 2) == 0, do: b0_pool, else: b1_pool
    work_rpc = pool_pick(b_pool, seq)

    r_auth = make_ref()
    r_work = make_ref()

    send(auth_rpc, {:call, self(), r_auth, "AUTH ", [" ", user, " ", token, "\n"]})

    send(
      work_rpc,
      {:call, self(), r_work, "WORK ",
       [" ", kind, " ", :erlang.integer_to_binary(seed), " ", :erlang.integer_to_binary(iters), "\n"]}
    )

    {cnt, sig} =
      receive do
        {:rpc_reply, ^r_auth, line} ->
          [_, _, c, s] = :binary.split(line, " ", [:global])
          {c, s}
      end

    digest =
      receive do
        {:rpc_reply, ^r_work, line} ->
          [_, _, d] = :binary.split(line, " ", [:global])
          d
      end

    jbody = ["{\"ok\":true,\"count\":", cnt, ",\"sig\":\"", sig, "\",\"digest\":", digest, "}"]
    jlen = :erlang.iolist_size(jbody)

    resp = [
      "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ",
      :erlang.integer_to_binary(jlen),
      "\r\nConnection: keep-alive\r\n\r\n",
      jbody
    ]

    case :gen_tcp.send(sock, resp) do
      :ok -> :continue
      _ -> :close
    end
  end

  defp dispatch_gw(sock, {auth_pool, b0_pool, b1_pool}, seq, "POST", "/shutdown", _body) do
    for pool <- [auth_pool, b0_pool, b1_pool] do
      rpc = pool_pick(pool, seq)
      ref = make_ref()
      send(rpc, {:call, self(), ref, "QUIT ", "\n"})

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

  defp dispatch_gw(sock, _pools, _seq, _m, _p, _b) do
    :gen_tcp.send(sock, "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n")
    :continue
  end
end
