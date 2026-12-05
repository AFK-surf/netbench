defmodule RaftLog do
  import Bitwise

  @fnv32_init 2_166_136_261
  @fnv32_prime 16_777_619

  def main(raw_args) do
    if :ets.whereis(:ac_tab) == :undefined do
      :ets.new(:ac_tab, [:named_table, :public, :set])
    end

    args = Enum.map(raw_args, &to_bin/1)

    case args do
      ["follower", port_s, _workers_s, ready] ->
        run_follower(:erlang.binary_to_integer(port_s), ready)

      ["leader", port_s, workers_s, ready, f1_s, f2_s] ->
        run_leader(
          :erlang.binary_to_integer(port_s),
          :erlang.binary_to_integer(workers_s),
          ready,
          :erlang.binary_to_integer(f1_s),
          :erlang.binary_to_integer(f2_s)
        )

      _ ->
        :erlang.halt(2)
    end
  end

  defp to_bin(x) when is_binary(x), do: x
  defp to_bin(x) when is_list(x), do: :erlang.list_to_binary(x)
  defp write_ready(""), do: :ok
  defp write_ready(path), do: :prim_file.write_file(path, "READY\n")

  defp fnv64_update(h, <<>>), do: h

  defp fnv64_update(h, <<b, rest::binary>>) do
    fnv64_update(bxor(h, b) * @fnv32_prime &&& 0xFFFFFFFF, rest)
  end

  defp hex_pad(n, width) do
    s = :erlang.integer_to_binary(n, 16)
    low = for(<<c <- s>>, into: <<>>, do: <<if(c >= ?A and c <= ?Z, do: c + 32, else: c)>>)
    pad = width - byte_size(low)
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

  # ---------------- Follower Node ----------------

  defp run_follower(port, ready) do
    wal = :ets.new(:fwal, [:set, :private])

    opts = [
      :inet,
      :binary,
      {:active, false},
      {:reuseaddr, true},
      {:nodelay, true},
      {:backlog, 128},
      {:packet, :line},
      {:recbuf, 65536},
      {:sndbuf, 65536}
    ]

    {:ok, l} = :gen_tcp.listen(port, opts)
    write_ready(ready)
    follower_accept_loop(l, wal, 0, 0, @fnv32_init)
  end

  defp follower_accept_loop(l, wal, last_idx, applied_idx, state_hash) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        :inet.setopts(sock, [{:active, true}])
        {li, ai, sh} = follower_conn_loop(sock, wal, last_idx, applied_idx, state_hash)
        :gen_tcp.close(sock)
        follower_accept_loop(l, wal, li, ai, sh)

      {:error, _} ->
        :ok
    end
  end

  defp follower_conn_loop(sock, wal, last_idx, applied_idx, state_hash) do
    receive do
      {:tcp, ^sock, raw} ->
        line = trim_nl(raw)

        case line do
          <<"AE ", rest::binary>> ->
            [term, idx_s, prev_s, commit_s, op] = split5(rest)
            idx = :erlang.binary_to_integer(idx_s)
            prev_idx = :erlang.binary_to_integer(prev_s)
            commit_idx = :erlang.binary_to_integer(commit_s)

            if prev_idx != last_idx do
              :gen_tcp.send(sock, ["NACK ", term, " ", :erlang.integer_to_binary(last_idx), "\n"])
              follower_conn_loop(sock, wal, last_idx, applied_idx, state_hash)
            else
              crc = :erlang.crc32([idx_s, ":", op])
              :ets.insert(wal, {idx, op, crc})
              {ai2, sh2} = apply_up_to(wal, applied_idx, min(commit_idx, idx), state_hash)
              :gen_tcp.send(sock, ["ACK ", term, " ", idx_s, " ", hex_pad(crc, 8), "\n"])
              follower_conn_loop(sock, wal, idx, ai2, sh2)
            end

          <<"SYNC ", commit_s::binary>> ->
            commit_idx = :erlang.binary_to_integer(commit_s)
            {ai2, sh2} = apply_up_to(wal, applied_idx, min(commit_idx, last_idx), state_hash)

            :gen_tcp.send(sock, [
              "STATE ",
              :erlang.integer_to_binary(last_idx),
              " ",
              :erlang.integer_to_binary(ai2),
              " ",
              hex_pad(sh2, 14),
              "\n"
            ])

            follower_conn_loop(sock, wal, last_idx, ai2, sh2)

          "QUIT" ->
            :gen_tcp.send(sock, "BYE\n")
            :gen_tcp.close(sock)
            :erlang.halt(0)

          _ ->
            follower_conn_loop(sock, wal, last_idx, applied_idx, state_hash)
        end

      {:tcp_closed, ^sock} ->
        {last_idx, applied_idx, state_hash}
    end
  end

  defp split5(bin) do
    [a, r1] = :binary.split(bin, " ")
    [b, r2] = :binary.split(r1, " ")
    [c, r3] = :binary.split(r2, " ")
    [d, e] = :binary.split(r3, " ")
    [a, b, c, d, e]
  end

  defp apply_up_to(_wal, applied, target, sh) when applied >= target, do: {applied, sh}

  defp apply_up_to(wal, applied, target, sh) do
    next = applied + 1
    [{^next, op, _crc}] = :ets.lookup(wal, next)
    apply_up_to(wal, next, target, fnv64_update(sh, op))
  end

  # ---------------- Leader Node ----------------

  defp run_leader(port, workers, ready, f1_port, f2_port) do
    coord = spawn(fn -> leader_coord_init(f1_port, f2_port, self()) end)
    # Wait until coordinator connected to both followers
    send(coord, {:wait_ready, self()})

    receive do
      :coord_ready -> :ok
    after
      10_000 -> exit(:follower_connect_timeout)
    end

    opts = [
      :inet,
      :binary,
      {:active, false},
      {:reuseaddr, true},
      {:nodelay, true},
      {:backlog, 1024},
      {:packet, :line},
      {:recbuf, 32768},
      {:sndbuf, 32768}
    ]

    {:ok, l} = :gen_tcp.listen(port, opts)
    write_ready(ready)

    for _ <- 1..max(1, workers) do
      spawn(fn -> leader_accept_loop(l, coord) end)
    end

    receive do
      :never -> :ok
    end
  end

  defp leader_coord_init(f1_port, f2_port, _parent) do
    wal = :ets.new(:lwal, [:set, :private])
    me = self()
    f0 = start_follower_link(0, f1_port, me)
    f1 = start_follower_link(1, f2_port, me)

    receive do
      {:wait_ready, p} -> send(p, :coord_ready)
    end

    leader_coord_loop(wal, f0, f1, 0, 0, @fnv32_init, 0, 0, %{}, nil, nil)
  end

  defp start_follower_link(fid, port, coord) do
    parent = self()

    sender =
      spawn(fn ->
        {:ok, sock} =
          :gen_tcp.connect(
            {127, 0, 0, 1},
            port,
            [:inet, :binary, {:active, false}, {:nodelay, true}, {:packet, :line}, {:recbuf, 65536}, {:sndbuf, 65536}],
            5000
          )

        reader = spawn(fn -> follower_link_reader(sock, fid, coord) end)
        :ok = :gen_tcp.controlling_process(sock, reader)
        send(reader, :go)
        send(parent, {:flink_ok, self()})
        flink_sender_loop(sock)
      end)

    receive do
      {:flink_ok, ^sender} -> sender
    after
      5000 -> exit(:flink_timeout)
    end
  end

  defp flink_sender_loop(sock) do
    receive do
      {:send, msg} ->
        batch = drain_send([msg], 63)

        case :gen_tcp.send(sock, batch) do
          :ok -> flink_sender_loop(sock)
          {:error, _} -> :ok
        end
    end
  end

  defp drain_send(acc, 0), do: :lists.reverse(acc)

  defp drain_send(acc, left) do
    receive do
      {:send, msg} -> drain_send([msg | acc], left - 1)
    after
      0 -> :lists.reverse(acc)
    end
  end

  defp follower_link_reader(sock, fid, coord) do
    receive do
      :go -> :ok
    end

    :inet.setopts(sock, [{:active, true}])
    flink_reader_loop(sock, fid, coord)
  end

  defp flink_reader_loop(sock, fid, coord) do
    receive do
      {:tcp, ^sock, raw} ->
        line = trim_nl(raw)

        case line do
          <<"ACK ", rest::binary>> ->
            [_term, idx_s | _] = :binary.split(rest, " ", [:global])
            send(coord, {:ack, fid, :erlang.binary_to_integer(idx_s)})

          <<"STATE ", _::binary>> ->
            send(coord, {:fstat, fid, line})

          "BYE" ->
            send(coord, {:fbye, fid})

          _ ->
            :ok
        end

        flink_reader_loop(sock, fid, coord)

      {:tcp_closed, ^sock} ->
        :ok
    end
  end

  defp leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, stat_req, quit_req) do
    receive do
      {:prop, from, req_id, op} ->
        prev = last_idx
        idx = prev + 1
        idx_s = :erlang.integer_to_binary(idx)
        crc = :erlang.crc32([idx_s, ":", op])
        :ets.insert(wal, {idx, op, crc})

        ae = [
          "AE 1 ",
          idx_s,
          " ",
          :erlang.integer_to_binary(prev),
          " ",
          :erlang.integer_to_binary(commit_idx),
          " ",
          op,
          "\n"
        ]

        send(f0, {:send, ae})
        send(f1, {:send, ae})
        waiters2 = Map.put(waiters, idx, {from, req_id})
        leader_coord_loop(wal, f0, f1, idx, commit_idx, state_hash, m0, m1, waiters2, stat_req, quit_req)

      {:ack, fid, idx} ->
        {m0n, m1n} =
          if fid == 0 do
            {max(m0, idx), m1}
          else
            {m0, max(m1, idx)}
          end

        quorum = min(last_idx, max(m0n, m1n))

        {ci2, sh2, waiters2} =
          commit_advance(wal, commit_idx, quorum, state_hash, waiters)

        leader_coord_loop(wal, f0, f1, last_idx, ci2, sh2, m0n, m1n, waiters2, stat_req, quit_req)

      {:stat, from} ->
        cmd = ["SYNC ", :erlang.integer_to_binary(commit_idx), "\n"]
        send(f0, {:send, cmd})
        send(f1, {:send, cmd})
        leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, {from, nil, nil}, quit_req)

      {:fstat, fid, line} ->
        case stat_req do
          {from, s0, s1} ->
            {s0n, s1n} = if fid == 0, do: {line, s1}, else: {s0, line}

            if s0n != nil and s1n != nil do
              out = [
                "STATE ",
                :erlang.integer_to_binary(commit_idx),
                " ",
                hex_pad(state_hash, 14),
                " f1=[",
                s0n,
                "] f2=[",
                s1n,
                "]\n"
              ]

              send(from, {:stat_reply, out})
              leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, nil, quit_req)
            else
              leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, {from, s0n, s1n}, quit_req)
            end

          _ ->
            leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, stat_req, quit_req)
        end

      {:quit, from} ->
        send(f0, {:send, "QUIT\n"})
        send(f1, {:send, "QUIT\n"})
        leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, stat_req, {from, 0})

      {:fbye, _fid} ->
        case quit_req do
          {from, 1} ->
            send(from, :quit_done)
            leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, stat_req, nil)

          {from, 0} ->
            leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, stat_req, {from, 1})

          _ ->
            leader_coord_loop(wal, f0, f1, last_idx, commit_idx, state_hash, m0, m1, waiters, stat_req, quit_req)
        end
    end
  end

  defp commit_advance(_wal, ci, quorum, sh, waiters) when ci >= quorum, do: {ci, sh, waiters}

  defp commit_advance(wal, ci, quorum, sh, waiters) do
    next = ci + 1
    [{^next, op, crc}] = :ets.lookup(wal, next)
    sh2 = fnv64_update(sh, op)

    waiters2 =
      case Map.pop(waiters, next) do
        {{from, req_id}, rest} ->
          msg = ["COMMIT ", req_id, " ", :erlang.integer_to_binary(next), " ", hex_pad(crc, 8), "\n"]
          send(from, {:committed, msg})
          rest

        {nil, rest} ->
          rest
      end

    commit_advance(wal, next, quorum, sh2, waiters2)
  end

  defp leader_accept_loop(l, coord) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        pid = spawn(fn -> leader_client_start(sock, coord) end)
        :ok = :gen_tcp.controlling_process(sock, pid)
        send(pid, :go)
        leader_accept_loop(l, coord)

      {:error, _} ->
        :ok
    end
  end

  defp leader_client_start(sock, coord) do
    receive do
      :go -> :ok
    end

    leader_client_loop(sock, coord)
  end

  defp leader_client_loop(sock, coord) do
    case :gen_tcp.recv(sock, 0) do
      {:ok, raw} ->
        line = trim_nl(raw)

        case line do
          <<"PROP ", rest::binary>> ->
            [req_id, op] = :binary.split(rest, " ")
            send(coord, {:prop, self(), req_id, op})

            receive do
              {:committed, msg} ->
                case :gen_tcp.send(sock, msg) do
                  :ok -> leader_client_loop(sock, coord)
                  _ -> :gen_tcp.close(sock)
                end
            end

          "STAT" ->
            send(coord, {:stat, self()})

            receive do
              {:stat_reply, out} ->
                :gen_tcp.send(sock, out)
                leader_client_loop(sock, coord)
            end

          "QUIT" ->
            send(coord, {:quit, self()})

            receive do
              :quit_done -> :ok
            after
              2000 -> :ok
            end

            :gen_tcp.send(sock, "BYE\n")
            :gen_tcp.close(sock)
            :erlang.halt(0)

          _ ->
            leader_client_loop(sock, coord)
        end

      {:error, _} ->
        :gen_tcp.close(sock)
    end
  end
end
