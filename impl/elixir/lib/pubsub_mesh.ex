defmodule PubsubMesh do
  def main(raw_args) do
    if :ets.whereis(:ac_tab) == :undefined do
      :ets.new(:ac_tab, [:named_table, :public, :set])
    end

    args = Enum.map(raw_args, &to_bin/1)

    case args do
      [node_s, cport_s, mport_s, workers_s, ready, p1_s, p2_s] ->
        run_broker(
          :erlang.binary_to_integer(node_s),
          :erlang.binary_to_integer(cport_s),
          :erlang.binary_to_integer(mport_s),
          :erlang.binary_to_integer(workers_s),
          ready,
          :erlang.binary_to_integer(p1_s),
          :erlang.binary_to_integer(p2_s)
        )

      _ ->
        :erlang.halt(2)
    end
  end

  defp to_bin(x) when is_binary(x), do: x
  defp to_bin(x) when is_list(x), do: :erlang.list_to_binary(x)
  defp write_ready(""), do: :ok
  defp write_ready(path), do: :prim_file.write_file(path, "READY\n")

  defp run_broker(_node_id, client_port, mesh_port, workers, ready, peer1, peer2) do
    # Bag ETS table: {topic_bin, sender_pid} with read_concurrency for lock-free fan-out reads
    sub_tab = :ets.new(:subs, [:bag, :public, {:read_concurrency, true}, {:write_concurrency, true}])

    listen_opts = [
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

    {:ok, mesh_l} = :gen_tcp.listen(mesh_port, listen_opts)
    {:ok, client_l} = :gen_tcp.listen(client_port, listen_opts)

    spawn(fn -> mesh_accept_loop(mesh_l, sub_tab) end)

    p1_pid = start_peer_sender(peer1)
    p2_pid = start_peer_sender(peer2)
    peers = {p1_pid, p2_pid}

    write_ready(ready)

    for _ <- 1..max(1, workers) do
      spawn(fn -> client_accept_loop(client_l, sub_tab, peers) end)
    end

    receive do
      :never -> :ok
    end
  end

  defp mesh_accept_loop(l, sub_tab) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        pid = spawn(fn -> mesh_conn_start(sock, sub_tab) end)
        :ok = :gen_tcp.controlling_process(sock, pid)
        send(pid, :go)
        mesh_accept_loop(l, sub_tab)

      {:error, _} ->
        :ok
    end
  end

  defp mesh_conn_start(sock, sub_tab) do
    receive do
      :go -> :ok
    end

    :inet.setopts(sock, [{:active, true}])
    mesh_recv_loop(sock, sub_tab)
  end

  defp mesh_recv_loop(sock, sub_tab) do
    receive do
      {:tcp, ^sock, <<"FWD ", rest::binary>>} ->
        case :binary.split(rest, " ") do
          [topic, _] ->
            deliver_local(sub_tab, topic, <<"MSG ", rest::binary>>)

          _ ->
            :ok
        end

        mesh_recv_loop(sock, sub_tab)

      {:tcp, ^sock, _} ->
        mesh_recv_loop(sock, sub_tab)

      {:tcp_closed, ^sock} ->
        :ok
    end
  end

  defp start_peer_sender(port) do
    parent = self()

    pid =
      spawn(fn ->
        sock = connect_retry(port, 200)
        send(parent, {:peer_ok, self()})
        sender_loop(sock)
      end)

    receive do
      {:peer_ok, ^pid} -> pid
    after
      10_000 -> exit(:peer_connect_timeout)
    end
  end

  defp connect_retry(port, left) when left > 0 do
    case :gen_tcp.connect(
           {127, 0, 0, 1},
           port,
           [:inet, :binary, {:active, false}, {:nodelay, true}, {:sndbuf, 65536}],
           1000
         ) do
      {:ok, sock} ->
        sock

      {:error, _} ->
        receive do
        after
          10 -> connect_retry(port, left - 1)
        end
    end
  end

  defp connect_retry(_port, 0), do: exit(:peer_connect_failed)

  defp sender_loop(sock) do
    receive do
      {:send, msg} ->
        batch = drain_send([msg], 63)

        case :gen_tcp.send(sock, batch) do
          :ok -> sender_loop(sock)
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

  defp deliver_local(sub_tab, topic, msg) do
    subs = :ets.lookup(sub_tab, topic)
    send_all_subs(subs, msg)
  end

  defp send_all_subs([], _msg), do: :ok

  defp send_all_subs([{_topic, pid} | rest], msg) do
    send(pid, {:send, msg})
    send_all_subs(rest, msg)
  end

  defp client_accept_loop(l, sub_tab, peers) do
    case :gen_tcp.accept(l) do
      {:ok, sock} ->
        pid = spawn(fn -> client_conn_start(sock, sub_tab, peers) end)
        :ok = :gen_tcp.controlling_process(sock, pid)
        send(pid, :go)
        client_accept_loop(l, sub_tab, peers)

      {:error, _} ->
        :ok
    end
  end

  defp client_conn_start(sock, sub_tab, peers) do
    receive do
      :go -> :ok
    end

    :inet.setopts(sock, [{:active, :once}])
    client_recv_loop(sock, sub_tab, peers, nil)
  end

  defp client_recv_loop(sock, sub_tab, peers, sub_sender) do
    receive do
      {:tcp, ^sock, <<"SUB ", rest::binary>>} ->
        topic = trim_nl(rest)

        sender =
          case sub_sender do
            nil -> spawn(fn -> sender_loop(sock) end)
            p -> p
          end

        :ets.insert(sub_tab, {topic, sender})
        send(sender, {:send, <<"SUBOK ", topic::binary, "\n">>})
        :inet.setopts(sock, [{:active, :once}])
        client_recv_loop(sock, sub_tab, peers, sender)

      {:tcp, ^sock, <<"PUB ", rest::binary>>} ->
        case :binary.split(rest, " ") do
          [topic, rest2] ->
            case :binary.split(rest2, " ") do
              [msg_id, _] ->
                deliver_local(sub_tab, topic, <<"MSG ", rest::binary>>)
                fwd = <<"FWD ", rest::binary>>
                {p1, p2} = peers
                send(p1, {:send, fwd})
                send(p2, {:send, fwd})
                :gen_tcp.send(sock, <<"PUBOK ", msg_id::binary, "\n">>)

              _ ->
                :ok
            end

          _ ->
            :ok
        end

        :inet.setopts(sock, [{:active, :once}])
        client_recv_loop(sock, sub_tab, peers, sub_sender)

      {:tcp, ^sock, <<"QUIT", _::binary>>} ->
        :gen_tcp.send(sock, "BYE\n")
        :gen_tcp.close(sock)
        :erlang.halt(0)

      {:tcp_closed, ^sock} ->
        :ok

      {:tcp_error, ^sock, _} ->
        :ok
    end
  end

  defp trim_nl(bin) do
    sz = byte_size(bin)

    cond do
      sz >= 2 and :binary.part(bin, sz - 2, 2) == "\r\n" -> :binary.part(bin, 0, sz - 2)
      sz >= 1 and :binary.at(bin, sz - 1) == ?\n -> :binary.part(bin, 0, sz - 1)
      true -> bin
    end
  end
end
