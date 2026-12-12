"""PoE2 Companion — Decky Loader plugin.

Лут-фільтри NeverSink, білди для вбудованого Build Planner, стан кампанії з Client.txt,
ціни poe.ninja. Не пов'язаний із Grinding Gear Games. Нічого не робить у грі сам —
лише файли, які гра офіційно читає, і текст у буфер обміну за натисканням.
"""
import asyncio
import os
import sys

import decky

_DIR = getattr(decky, "DECKY_PLUGIN_DIR", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_DIR, "backend"))
import poe2c as P  # noqa: E402

P.set_home(decky.DECKY_USER_HOME)


def _ok(**kw):
    return {"ok": True, **kw}


def _err(e):
    decky.logger.warning(f"poe2c: {e!r}")
    return {"ok": False, "error": str(e) or e.__class__.__name__}


async def _run(fn, *a):
    try:
        return await asyncio.to_thread(fn, *a)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(str(e)) from e


class Plugin:
    async def status(self):
        try:
            loc = await _run(P.locate)
            return _ok(**loc, filter=await _run(P.filter_status, loc["docs"]),
                       builds=await _run(P.list_builds, loc["docs"]))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def filter_options(self):
        return _ok(strictness=P.STRICTNESS, styles=P.STYLES, name=P.FILTER_NAME)

    async def install_filter(self, strictness, style):
        try:
            return _ok(**await _run(P.install_filter, strictness, style))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def import_build(self, url):
        try:
            return _ok(build=await _run(P.import_build_url, url))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def downloads(self):
        try:
            return _ok(files=await _run(P.downloads))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def import_download(self, path):
        try:
            return _ok(build=await _run(P.import_download, path))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def read_build(self, file):
        try:
            return _ok(**await _run(P.read_build, file))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def delete_build(self, file):
        try:
            await _run(P.delete_build, file)
            return _ok()
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def client_state(self):
        try:
            loc = await _run(P.locate)
            if not loc["client"]:
                return _ok(found=False)
            lines = await _run(P.tail_lines, loc["client"])
            return _ok(found=True, **P.parse_client(lines))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def prices(self, kind="Currency"):
        try:
            return _ok(**await _run(P.prices, kind))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def _main(self):
        decky.logger.info("PoE2 Companion запущено")

    async def _unload(self):
        pass
