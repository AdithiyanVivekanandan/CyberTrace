"""Runs both demo shops on this machine. Run: make shops"""

import argparse
import asyncio

import uvicorn

from cybertrace.shops.app import Shop, chat_shop, form_shop

PORTS = {"enquiry form": (form_shop, 8010), "chat widget": (chat_shop, 8011)}


async def serve(changed: bool) -> None:
    servers = []
    for name, (build, port) in PORTS.items():
        config = uvicorn.Config(
            build(Shop(changed=changed)), host="127.0.0.1", port=port, log_level="warning"
        )
        servers.append(uvicorn.Server(config))
        print(f"{name}: http://127.0.0.1:{port}/contact")  # noqa: T201 - a command for people
    await asyncio.gather(*(server.serve() for server in servers))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--changed", action="store_true", help="the changed layouts")
    asyncio.run(serve(parser.parse_args().changed))


if __name__ == "__main__":
    main()
