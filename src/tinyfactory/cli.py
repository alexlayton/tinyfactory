from __future__ import annotations

import argparse
import logging
import sys
import threading

from . import config as cfgmod
from .agent import harness_runner, stub_runner
from .factory import Factory
from .router import route


def make_provider(cfg):
    from .jira import Jira

    return Jira(cfg.jira_url, cfg.jira_token, cfg.jira_email, labels=cfg.labels, jql_extra=cfg.jql_extra,
                projects=cfg.jira_projects, board_id=cfg.jira_board_id)


def serve(cfg, factory: Factory, watch: bool = True) -> None:
    import uvicorn

    from .dashboard import create_app

    t = None
    if watch:
        t = threading.Thread(target=factory.run_forever, name="factory", daemon=True)
        t.start()
    print(f"dashboard: http://{cfg.dashboard_host}:{cfg.dashboard_port}")
    try:
        uvicorn.run(create_app(cfg, factory.store), host=cfg.dashboard_host,
                    port=cfg.dashboard_port, log_level="warning")
    finally:
        factory.stop.set()
        if t:
            t.join(timeout=5)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tinyfactory", description="Tiny software factory")
    ap.add_argument("-c", "--config", default="factory.toml")
    ap.add_argument("--stub-agent", action="store_true", help="use a scripted agent (no model calls)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("projects", help="list projects in the workspace")
    p = sub.add_parser("route", help="show which project a ticket routes to (no writes)")
    p.add_argument("key")
    p = sub.add_parser("run", help="process one ticket now")
    p.add_argument("key")
    sub.add_parser("poll", help="poll once and process matching tickets")
    sub.add_parser("watch", help="poll forever (resumes interrupted work first)")
    sub.add_parser("serve", help="watch + web dashboard")
    sub.add_parser("check", help="verify Jira connection, project/board and the polling JQL")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    runner = stub_runner() if args.stub_agent else harness_runner

    cfg = cfgmod.load(args.config)
    if args.cmd == "projects":
        for pr in cfg.projects:
            print(f"{pr.name}\t{pr.path}\t{pr.description}")
        return 0
    provider = make_provider(cfg)
    if args.cmd == "check":
        print("\n".join(provider.check()))
    elif args.cmd == "route":
        r = route(provider.get_issue(args.key), cfg, runner)
        print(f"project={r.project.name if r.project else None} confidence={r.confidence:.2f} "
              f"method={r.method}\n{r.reasoning}")
        return 0 if r.ok else 1
    elif args.cmd == "serve":
        serve(cfg, Factory(cfg, provider, runner))
    else:
        f = Factory(cfg, provider, runner)
        if args.cmd == "run":
            print(f.process(provider.get_issue(args.key)))
        elif args.cmd == "poll":
            f.recover()
            print(f.poll_once())
        else:
            f.run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
