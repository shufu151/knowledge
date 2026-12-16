"""Measure authenticated API and retrieval latency without changing documents."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from getpass import getpass
import json
from pathlib import Path
from statistics import mean
from time import perf_counter
from urllib.parse import urljoin

import requests


def percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * fraction)))
    return ordered[position]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="新版前端地址")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--cases-json", type=Path, help="可选检索样本 JSON 数组")
    args = parser.parse_args()
    if not 1 <= args.workers <= 100 or not 1 <= args.requests <= 10000:
        parser.error("workers 需为 1–100，requests 需为 1–10000。")
    base = args.base_url.rstrip("/") + "/"
    username = input("测试账号：").strip()
    password = getpass("测试密码：")
    session = requests.Session()
    login = session.post(
        urljoin(base, "api/v1/auth/login"),
        json={"username": username, "password": password},
        timeout=30,
    )
    login.raise_for_status()
    cookie = "; ".join(f"{key}={value}" for key, value in session.cookies.get_dict().items())
    headers = {"Cookie": cookie}
    if args.cases_json:
        cases = json.loads(args.cases_json.read_text(encoding="utf-8"))
        if not isinstance(cases, list) or not cases:
            parser.error("cases-json 须为非空数组。")
        body = {"cases": cases, "top_k": 10}
        path = "api/v1/evaluation/retrieval"
        method = "POST"
    else:
        body = None
        path = "api/v1/conversations"
        method = "GET"

    def request_once(_):
        started = perf_counter()
        try:
            response = requests.request(
                method, urljoin(base, path), json=body, headers=headers, timeout=180,
            )
            elapsed = (perf_counter() - started) * 1000
            response.raise_for_status()
            return elapsed, None
        except Exception as error:
            return (perf_counter() - started) * 1000, str(error)

    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = [executor.submit(request_once, index) for index in range(args.requests)]
        for future in as_completed(futures):
            results.append(future.result())
    latencies = [elapsed for elapsed, _ in results]
    errors = [error for _, error in results if error]
    report = {
        "endpoint": "/" + path,
        "workers": args.workers,
        "requests": args.requests,
        "successes": len(latencies) - len(errors),
        "failures": len(errors),
        "latency_ms": {
            "mean": round(mean(latencies), 1),
            "p50": round(percentile(latencies, 0.50), 1),
            "p95": round(percentile(latencies, 0.95), 1),
            "max": round(max(latencies), 1),
        },
        "errors": errors[:10],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
