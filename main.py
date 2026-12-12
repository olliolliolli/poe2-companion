"""PoE2 Companion — Decky Loader plugin.

Лут-фільтри NeverSink, білди для вбудованого Build Planner, стан кампанії з Client.txt,
ціни poe.ninja. Не пов'язаний із Grinding Gear Games. Нічого не робить у грі сам —
лише файли, які гра офіційно читає, і текст у буфер обміну за натисканням.
"""
import asyncio
import os
import shutil
import sys

import decky

# Decky сам додає py_modules у sys.path; запасний варіант — для ручного запуску
_PM = os.path.join(getattr(decky, "DECKY_PLUGIN_DIR", os.path.dirname(os.path.abspath(__file__))), "py_modules")
if os.path.isdir(_PM) and _PM not in sys.path:
    sys.path.insert(0, _PM)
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
                       builds=await _run(P.list_builds, loc["docs"]),
                       tracked=await _run(P.tracked_builds, loc["docs"]))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def refresh_latest(self):
        """Тег свіжого NeverSink з GitHub — у фоні, щоб статус не чекав мережу."""
        try:
            return _ok(tag=(await _run(P.filter_latest))["tag"])
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def filter_options(self):
        return _ok(strictness=P.STRICTNESS, styles=P.STYLES)

    async def install_filter(self, strictness, style):
        try:
            return _ok(**await _run(P.install_filter, strictness, style))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def activate_filter(self, name=None):
        try:
            return _ok(**await _run(P.activate_filter, name))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def mark_checked(self, link):
        try:
            await _run(P.mark_checked, str(link)[:300])
            return _ok()
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def import_build(self, url):
        try:
            return _ok(build=await _run(P.import_build_url, url))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def downloads(self, since=0):
        try:
            return _ok(files=await _run(P.downloads, None, int(since or 0)))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def import_bundle(self, paths):
        try:
            return _ok(**await _run(P.import_bundle, list(paths or [])))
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
            if not await _run(P.game_running):
                return _ok(found=True, running=False)
            lines = await _run(P.tail_lines, P.client_source(loc["client"]))
            st = await _run(P.parse_client, P.session_lines(lines))
            st["stage"] = await _run(P.stage_for, st.get("level"), loc["docs"], st.get("cls"))
            st.pop("whispers", None)
            return _ok(found=True, running=True, **st)
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def prices(self, kind="Currency"):
        try:
            return _ok(**await _run(P.prices, kind))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def _main(self):
        decky.logger.info("PoE2 Companion запущено")
        try:
            r = await _run(P.migrate_filter_name)
            if r and r not in ("later", "renamed"):
                decky.logger.info(f"фільтр Decky перейменовано на «{r}»")
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"міграція назви фільтра: {e!r}")

    async def _unload(self):
        pass

    async def _uninstall(self):
        # кеш і налаштування плагіна; фільтр Decky.filter і білди в теці гри лишаються — вони твої
        for d in (P.CACHE, P.DATA):
            shutil.rmtree(d, ignore_errors=True)
