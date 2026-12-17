#!/usr/bin/env python3
"""Raise outbound bandwidth on each primary node in an ElastiCache cluster."""
import argparse
import multiprocessing as mp
import os
import random
import signal
import time

from valkey.cluster import ValkeyCluster


def connect(host, port):
    """Connect with a cluster-aware client that follows the cluster topology."""
    while True:
        try:
            return ValkeyCluster(host=host, port=port, ssl=True, socket_timeout=5)
        except Exception as exc:
            print(f"Waiting for the cluster: {exc}", flush=True)
            time.sleep(2)


def preload(args):
    """Write large values across the key space so that every shard holds data."""
    client = connect(args.host, args.port)
    value = os.urandom(args.value_size)
    pipe = client.pipeline()
    for i in range(args.keys):
        pipe.set(f"ecload:{i}", value)
        if i % 50 == 49:
            pipe.execute()
    pipe.execute()
    client.close()


def reader(args, stop_at, sent, errors):
    """Read random keys until the stop time. Each GET returns a full value."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    client = connect(args.host, args.port)
    rnd = random.Random()
    batch = 0
    while time.time() < stop_at:
        try:
            batch += len(client.get(f"ecload:{rnd.randrange(args.keys)}") or b"")
        except Exception:
            # Slots move while the cluster reshards, and the client retries.
            with errors.get_lock():
                errors.value += 1
            time.sleep(0.5)
            continue
        if batch >= 10_000_000:
            with sent.get_lock():
                sent.value += batch
            batch = 0


def primary_count(args):
    """Return the number of primaries, which equals the number of shards."""
    client = connect(args.host, args.port)
    count = len(client.get_primaries())
    client.close()
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("CLUSTER_ENDPOINT"))
    parser.add_argument("--port", type=int, default=6379)
    parser.add_argument("--keys", type=int, default=20000)
    parser.add_argument("--value-size", type=int, default=102400)
    parser.add_argument("--workers", type=int, default=(os.cpu_count() or 2) * 2)
    parser.add_argument("--duration", type=int, default=1800)
    args = parser.parse_args()
    if not args.host:
        parser.error("Set CLUSTER_ENDPOINT or pass --host.")

    print(f"Writing {args.keys} keys of {args.value_size} bytes.", flush=True)
    preload(args)

    stop_at = time.time() + args.duration
    sent = mp.Value("d", 0.0)
    errors = mp.Value("i", 0)
    workers = [mp.Process(target=reader, args=(args, stop_at, sent, errors)) for _ in range(args.workers)]
    for worker in workers:
        worker.start()

    print(f"Reading with {args.workers} workers for {args.duration} seconds. Press Ctrl+C to stop.", flush=True)
    last = 0.0
    try:
        while time.time() < stop_at:
            time.sleep(15)
            total = sent.value
            mbps = (total - last) * 8 / 15 / 1_000_000
            last = total
            shards = primary_count(args)
            per_primary = mbps / shards if shards else 0
            print(
                f"{time.strftime('%H:%M:%S')} | {shards} shards | about {per_primary:,.0f} Mbps sent per primary"
                f" | errors {errors.value}",
                flush=True,
            )
    except KeyboardInterrupt:
        pass
    for worker in workers:
        worker.terminate()
    print("Load stopped.", flush=True)


if __name__ == "__main__":
    main()
