"""PoE2 Companion — Decky Loader plugin.

Лут-фільтри NeverSink, білди для вбудованого Build Planner, стан кампанії з Client.txt,
ціни poe.ninja. Не пов'язаний із Grinding Gear Games. Нічого не робить у грі сам —
лише файли, які гра офіційно читає, і текст у буфер обміну за натисканням.
"""
import asyncio
import json
import re
import os
import sys
import time

import decky

# Decky сам додає py_modules у sys.path; запасний варіант — для ручного запуску
_PM = os.path.join(getattr(decky, "DECKY_PLUGIN_DIR", os.path.dirname(os.path.abspath(__file__))), "py_modules")
if os.path.isdir(_PM) and _PM not in sys.path:
    sys.path.insert(0, _PM)
import poe2c as P  # noqa: E402
import items as IT  # noqa: E402
import pricing as PR  # noqa: E402
import i18n as I18N  # noqa: E402
from i18n import t as _t  # noqa: E402,F401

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
            res = await _run(P.install_filter, strictness, style)
            self.now_c = None                     # картка рекомендації фільтра — зникає одразу, не за 3.5 с
            return _ok(**res)
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def activate_filter(self, name=None):
        try:
            res = await _run(P.activate_filter, name)
            self.now_c = None
            return _ok(**res)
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

    async def delete_download(self, path):
        try:
            await _run(P.delete_download, path)
            return _ok()
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def delete_build(self, file):
        try:
            await _run(P.delete_build, file)
            return _ok()
        except Exception as e:  # noqa: BLE001
            return _err(e)

    def _now_state(self):
        """Стан гри для картки «Зараз у грі» і панелі поверх гри (кеш 3.5 с — обидва питають часто)."""
        c = getattr(self, "now_c", None)
        if c and time.time() - c[0] < 3.5:
            return c[1]
        loc = P.locate()
        if not loc["client"]:
            st = {"found": False}
        elif not P.game_running():
            st = {"found": True, "running": False}
        else:
            lines = P.session_lines(P.tail_lines(P.client_source(loc["client"])))
            st = P.with_last_char(P.parse_client(lines))
            st["stage"] = P.stage_for(st.get("level"), loc["docs"], st.get("cls"))
            st["tracker"] = P.build_now(st.get("level"), st.get("cls"), loc["docs"])
            st["guide"] = P.zone_guide(st.get("zone"))
            runs = P.map_runs(lines, st.get("char"))
            st["maps"] = P.map_summary(runs, getattr(self, "price_log", [])) if runs else None
            st["in_map"] = bool(runs and runs[-1]["open"] and runs[-1]["name"] == st.get("zone"))
            self.whispers = st.pop("whispers", None) or []
            sel = P.game_filter(loc["docs"])["selected"] if loc["docs"] else None
            st["filter_hint"] = P.filter_suggestion(st, selected=sel)
            st.update(found=True, running=True)
        self.now_c = (time.time(), st)
        return st

    def _ovl_alive(self):
        """Панель поверх гри зараз працює (увімкнена, не схована R4, процес живий) — тости дублювали б її."""
        proc = getattr(self, "ovl", None)
        return proc is not None and proc.returncode is None

    async def client_state(self):
        try:
            return _ok(**await _run(self._now_state), overlay_on=self._ovl_alive())
        except Exception as e:  # noqa: BLE001
            return _err(e)

    # ---------------- панель поверх гри (gamescope external overlay, окремий процес)

    def _ovl_settings(self):
        st = P.load_json(os.path.join(P.DATA, "overlay.json"), {}) or {}
        st.setdefault("enabled", True)
        st.setdefault("pos", "left")
        st.setdefault("scale", 1.0)
        st.pop("top", None)                   # пріоритет над лічильником FPS прибрано (0.8.1)
        return st

    async def overlay_settings(self):
        st = await _run(self._ovl_settings)
        st["running"] = bool(getattr(self, "ovl", None))
        st["hidden"] = bool(getattr(self, "ovl_hidden", False))
        st["perf"] = await _run(self._perf_overlay_on)
        st["r4"] = bool((await _run(self._item_settings)).get("r4"))
        return _ok(**st)

    async def set_overlay(self, key, value):
        st = await _run(self._ovl_settings)
        if key == "enabled":
            st[key] = bool(value)
        elif key == "pos" and value in ("left", "right"):
            st[key] = value
        elif key == "scale" and isinstance(value, (int, float)) and 0.5 <= value <= 2:
            st[key] = float(value)
        else:
            return _err(_t("невідоме налаштування"))
        await _run(P.save_json, os.path.join(P.DATA, "overlay.json"), st)
        if key == "enabled":
            self.ovl_hidden = False               # тумблер у меню головніший за R4
        self.ovl_last = None
        ev = getattr(self, "ovl_wake", None)
        if ev:
            ev.set()                              # перемалювати одразу
        return _ok(**st)

    @staticmethod
    def _x0(args):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LD_", "PYTHON"))}
        env["DISPLAY"] = ":0"
        try:
            import subprocess
            return subprocess.run(args, capture_output=True, text=True, env=env, timeout=3).stdout or ""
        except Exception:  # noqa: BLE001
            return ""

    def _perf_overlay_on(self):
        """Чи видно зараз лічильник продуктивності Steam (mangoapp тримає EXTERNAL_OVERLAY=1, лише коли видимий)."""
        tree = self._x0(["xwininfo", "-root", "-children"])
        for ln in tree.splitlines():
            if "mangoapp" in ln:
                m = re.match(r"\s*(0x[0-9a-f]+)", ln)
                if m and "= 1" in self._x0(["xprop", "-id", m.group(1), "GAMESCOPE_EXTERNAL_OVERLAY"]):
                    return True
        return False

    @staticmethod
    def _game_mode():
        """Сесія gamescope (Game Mode): є її сокет у /run/user/<uid>/ — без запуску xprop. Фокус (чия картинка
        на екрані) overlay.py стежить сам подіями X; тут лише вирішуємо, чи є сенс його запускати."""
        try:
            return any(n.startswith("gamescope-") for n in os.listdir(f"/run/user/{os.getuid()}"))
        except OSError:
            return False

    def _ovl_stop(self):
        proc, self.ovl = getattr(self, "ovl", None), None
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.stdin.close()                           # overlay.py на EOF виходить сам
        except Exception:  # noqa: BLE001
            pass
        try:
            proc.terminate()
        except ProcessLookupError:
            pass

    async def _ovl_start(self, script):
        """Запуск з паузою між падіннями: якщо процес вмирає одразу (нема gi чи :0) — не крутимо по колу."""
        if time.time() < getattr(self, "ovl_retry_at", 0):
            return
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LD_", "PYTHON"))}
        env["DISPLAY"] = ":0"
        log_dir = getattr(decky, "DECKY_PLUGIN_LOG_DIR", None) or P.DATA

        def _open_log():
            os.makedirs(log_dir, exist_ok=True)
            p = os.path.join(log_dir, "overlay.err")
            try:
                if os.path.getsize(p) > 512 * 1024:
                    os.replace(p, p + ".1")           # одна стара копія — не безкінечний ріст
            except OSError:
                pass
            return open(p, "ab")

        err = await _run(_open_log)
        try:
            self.ovl = await asyncio.create_subprocess_exec(
                "/usr/bin/python3", "-I", script, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL, stderr=err, env=env)
        finally:
            err.close()                                  # дочірній процес тримає свою копію дескриптора
        self.ovl_t0 = time.time()
        self.ovl_last = None

    def _ovl_died(self):
        quick = time.time() - getattr(self, "ovl_t0", 0) < 10
        self.ovl_fails = getattr(self, "ovl_fails", 0) + 1 if quick else 0
        self.ovl_retry_at = time.time() + min(60, 3 * 2 ** self.ovl_fails)
        self.ovl = None

    async def _ovl_loop(self):
        script = os.path.join(os.path.dirname(P.__file__), "overlay.py")
        self.ovl_wake = asyncio.Event()
        view, tick = ("", []), 0
        while True:
            idle = False
            try:
                cfg = await _run(self._ovl_settings)
                game = await _run(P.game_running)
                if not game:
                    self.ovl_hidden = False              # R4 ховає лише до кінця сесії гри
                    idle = True                          # гри нема — перевіряємо рідше
                want = bool(cfg.get("enabled")) and not getattr(self, "ovl_hidden", False) and bool(game)
                # нема сесії gamescope → не Game Mode, панель не потрібна
                running = want and await _run(self._game_mode)
                proc = getattr(self, "ovl", None)
                if proc is not None and proc.returncode is not None:
                    self._ovl_died()
                if not running:
                    self._ovl_stop()
                    view, tick = ("", []), 0
                else:
                    if getattr(self, "ovl", None) is None:
                        await self._ovl_start(script)
                    if tick % 3 == 0:                    # стан гри — раз на 3 с; секундний тік — для картки L4
                        try:
                            view = P.overlay_view(await _run(self._now_state))
                        except Exception as e:  # noqa: BLE001
                            decky.logger.warning(f"панель: стан гри: {e!r}")
                            view = ("", [])              # сховати, але процес не чіпати
                    tick += 1
                    title, lines = view
                    note = getattr(self, "ovl_note", None)
                    if note and note.get("until", 0) < time.time():
                        note = self.ovl_note = None
                    # "app": панель видно лише над грою — overlay.py сам стежить за GAMESCOPE_FOCUSED_APP_GFX
                    msg = {"title": title, "lines": lines, "show": bool(title or lines or note), "app": int(P.APPID),
                           "pos": cfg.get("pos", "left"), "scale": float(cfg.get("scale") or 1.0),
                           "note": {k: v for k, v in note.items() if k != "until"} if note else None}
                    if self.ovl is not None and msg != getattr(self, "ovl_last", None):
                        self.ovl.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
                        # завислий процес не читає stdin: без тайм-ауту drain() колись повісив би весь цикл
                        await asyncio.wait_for(self.ovl.stdin.drain(), 3)
                        self.ovl_last = msg
            except Exception as e:  # noqa: BLE001
                decky.logger.warning(f"панель поверх гри: {e!r}")
                self._ovl_stop()
                self._ovl_died()
            try:
                await asyncio.wait_for(self.ovl_wake.wait(), 5 if idle else 1)
                self.ovl_wake.clear()
                tick = 0                                 # змінили налаштування — перерахувати одразу
            except asyncio.TimeoutError:
                pass

    async def prices(self, kind="Currency"):
        try:
            return _ok(**await _run(P.prices, kind))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    # ---------------- порівняння предметів (Ctrl+C у грі → сторож буфера → вердикт поверх гри)

    def _item_settings(self):
        return P.load_json(os.path.join(P.DATA, "items.json"), {}) or {}

    def _league_cached(self):
        """Ліга без мережі: з пам'яті (_league) або з кешу цін poe.ninja; вкладку питають кожні 4 с."""
        c = getattr(self, "league_c", None)
        if c:
            return c[0]
        return (P.load_json(os.path.join(P.CACHE, "prices_Currency.json"), {}) or {}).get("league") or ""

    async def item_settings(self):
        st = await _run(self._item_settings)
        st["league"] = await _run(self._league_cached)
        st.pop("l4_backup", None)
        st.pop("r4_backup", None)
        st["last"] = getattr(self, "last_item", None)
        st["last_price"] = getattr(self, "last_price", None)
        st.setdefault("price", True)
        st["watching"] = bool(getattr(self, "clip", None))
        st["seen_items"] = getattr(self, "seen_items", 0)
        return _ok(**st)

    async def set_item_compare(self, on):
        st = await _run(self._item_settings)
        st["enabled"] = bool(on)
        await _run(P.save_json, os.path.join(P.DATA, "items.json"), st)
        return _ok(enabled=st["enabled"])

    async def set_price_check(self, on):
        st = await _run(self._item_settings)
        st["price"] = bool(on)
        await _run(P.save_json, os.path.join(P.DATA, "items.json"), st)
        return _ok(price=st["price"])

    async def l4_backup(self, data=None):
        """Резервна копія прив'язки L4 до нашої зміни (для «Прибрати»)."""
        st = await _run(self._item_settings)
        if data is not None:
            if not st.get("l4_backup"):
                st["l4_backup"] = data
            await _run(P.save_json, os.path.join(P.DATA, "items.json"), st)
        return _ok(backup=st.get("l4_backup"))

    async def l4_set_state(self, bound):
        st = await _run(self._item_settings)
        st["l4"] = bool(bound)
        st["enabled"] = bool(bound)              # без L4 буфер не читаємо (приватність)
        if not bound:
            st.pop("l4_backup", None)
        await _run(P.save_json, os.path.join(P.DATA, "items.json"), st)
        return _ok()

    # ---------------- R4 → оверлей увімк./вимк. (Steam Input: R4 → Pause; keywatch.py бачить Pause пасивно)

    async def _key_loop(self):
        script = os.path.join(os.path.dirname(P.__file__), "keywatch.py")
        self.key_fails = 0
        while True:
            try:
                st = await _run(self._item_settings)
                want = bool(st.get("r4")) and await _run(P.game_running)
                proc = getattr(self, "keyw", None)
                if want and proc is None:
                    env = {k: v for k, v in os.environ.items() if not k.startswith(("LD_", "PYTHON"))}
                    try:
                        disp = sorted(":" + f[1:] for f in os.listdir("/tmp/.X11-unix") if f[1:].isdigit())
                    except OSError:
                        disp = []
                    self.keyw = await asyncio.create_subprocess_exec(
                        "/usr/bin/python3", "-I", script, "Pause", *(disp or [":0", ":1"]),
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env)
                    asyncio.get_event_loop().create_task(self._key_read(self.keyw))
                elif not want and proc is not None:
                    self._key_stop()
            except Exception as e:  # noqa: BLE001
                decky.logger.warning(f"сторож R4: {e!r}")
            await asyncio.sleep(min(60, 5 * (1 + getattr(self, "key_fails", 0))))

    def _key_stop(self):
        proc, self.keyw = getattr(self, "keyw", None), None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass

    async def _key_read(self, proc):
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if "key" in msg:
                    await self._r4_toggle()
                elif msg.get("ready"):
                    self.key_fails = 0
                elif msg.get("error"):
                    decky.logger.warning(f"сторож R4: {msg['error']}")
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"сторож R4 (читання): {e!r}")
        finally:
            await self._reap(proc)
            if proc.returncode not in (None, 0, -15):
                self.key_fails = getattr(self, "key_fails", 0) + 1
            if proc.returncode is not None:
                decky.logger.info(f"сторож R4 завершився з кодом {proc.returncode}")
            if getattr(self, "keyw", None) is proc:
                self.keyw = None

    @staticmethod
    async def _reap(proc):
        """Кінець stdout приходить раніше за код виходу: чекаємо його до 2 с, інакше — зупиняємо."""
        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), 2)
            except asyncio.TimeoutError:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass

    async def _r4_toggle(self):
        now = time.monotonic()
        if now - getattr(self, "r4_t", 0.0) < 0.6:
            return
        self.r4_t = now
        # лише до кінця сесії: overlay.json (тумблер у меню) не чіпаємо, прапорець скидається, коли гра закрита
        self.ovl_hidden = not getattr(self, "ovl_hidden", False)
        on = not self.ovl_hidden and bool((await _run(self._ovl_settings)).get("enabled"))
        self.ovl_last = None
        ev = getattr(self, "ovl_wake", None)
        if ev:
            ev.set()                                      # _ovl_loop зупинить або запустить панель одразу
        decky.logger.info(f"R4: оверлей {'показано' if on else 'сховано'}")
        await decky.emit("p2c_ovl", {"enabled": on})

    async def r4_backup(self, data=None):
        """Резервна копія прив'язки R4 до нашої зміни (для «Прибрати»)."""
        st = await _run(self._item_settings)
        if data is not None:
            if not st.get("r4_backup"):
                st["r4_backup"] = data
            await _run(P.save_json, os.path.join(P.DATA, "items.json"), st)
        return _ok(backup=st.get("r4_backup"))

    async def r4_set_state(self, bound):
        st = await _run(self._item_settings)
        st["r4"] = bool(bound)
        if not bound:
            st.pop("r4_backup", None)
        await _run(P.save_json, os.path.join(P.DATA, "items.json"), st)
        return _ok()

    def _league(self):
        c = getattr(self, "league_c", None)
        if c and time.time() - c[1] < 3600:
            return c[0]
        try:
            lg = P.league()
        except Exception:  # noqa: BLE001
            lg = c[0] if c else "Standard"
        self.league_c = (lg, time.time())
        return lg

    async def _price_worker(self):
        self.price_busy = True
        try:
            while getattr(self, "price_text", None):
                text, self.price_text = self.price_text, None    # перемагає останній предмет
                try:
                    pr = await _run(self._on_price, text)
                    if not pr.get("quiet"):
                        wn = getattr(self, "way_note", None)
                        if pr.get("ok") and wn and wn[0] == text:
                            # вейстоун: одна картка — вердикт і ціна; окрема картка ціни перекрила б вердикт
                            card = dict(wn[1], big=pr.get("text") or "", lines=list(wn[1].get("lines") or [])[:2])
                        else:
                            card = {"title": pr.get("title") or "", "big": pr.get("text") or "",
                                    "lines": [pr["detail"]] if pr.get("detail") else []}
                        if not (pr.get("ok") and await self._note(card)):   # ціна — у грі під рукою, картка оверлею
                            await decky.emit("p2c_price", pr)
                except Exception as e:  # noqa: BLE001
                    decky.logger.warning(f"ціна предмета: {e!r}")
        finally:
            self.price_busy = False

    def _on_price(self, text):
        import hashlib
        key = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
        c = getattr(self, "price_c", None)
        if c and c[0] == key and time.time() - c[1]["t"] < 300:
            return c[1]                                     # той самий предмет ще раз — без нових запитів
        item = IT.parse_item(text)
        res = PR.price_item(item, self._league())
        res["title"] = item.get("name") or item.get("base") or _t("Предмет")
        res["t"] = int(time.time())
        self.last_price = res
        if res.get("ok"):
            self.price_c = (key, res)
            if res.get("ex"):
                self.price_log = (getattr(self, "price_log", []) + [(time.time(), float(res["ex"]))])[-300:]
        return res

    def _on_item(self, text):
        """L4: вердикт лише для вейстоунів (небезпечні моди під білд); решта предметів — тільки ціна."""
        self.seen_items = getattr(self, "seen_items", 0) + 1
        item = IT.parse_item(text)
        if (item.get("cls") or "").lower() != "waystones":
            return None
        loc = P.locate()
        char = {}
        if loc["client"]:
            char = P.parse_client(P.session_lines(P.tail_lines(P.client_source(loc["client"]), 256 << 10)))
        char = P.with_last_char(char)            # рівень у журналі — лише на підвищенні; як у картці «Зараз у грі»
        build, name, _f, _s = P._build_for(char.get("level"), loc["docs"], char.get("cls"))
        res = IT.evaluate(item, build, char.get("level"))
        res["build"] = name
        res["t"] = int(time.time())
        self.last_item = res
        return res

    async def _note(self, note, secs=8):
        """Картка L4 в оверлеї гри (як ціни в Overwolf). False — оверлей вимкнений/не працює: тоді тост."""
        cfg = await _run(self._ovl_settings)
        proc = getattr(self, "ovl", None)
        if not cfg.get("enabled") or proc is None or proc.returncode is not None:
            return False
        self.ovl_note = dict(note, until=time.time() + secs)
        ev = getattr(self, "ovl_wake", None)
        if ev:
            ev.set()
        return True

    async def _trade_loop(self):
        """Покупці з торгового сайту пишуть у шепіт — картка в грі (або тост), щоб не проґавити на Deck."""
        seen = None
        while True:
            try:
                if await _run(P.game_running):
                    await _run(self._now_state)
                    ws = list(getattr(self, "whispers", []) or [])
                    keys = [(w.get("t"), w.get("who"), w.get("msg")) for w in ws]
                    if seen is None:
                        seen = set(keys)                         # старі шепоти до запуску — не сповіщаємо
                    for w, key in zip(ws, keys):
                        if key in seen:
                            continue
                        seen.add(key)
                        tr = P.trade_request(w.get("msg"))
                        if tr:
                            await self._trade_alert(w.get("who") or "", tr)
                else:
                    if seen is not None:                         # гру щойно закрили — довести перемикання фільтра
                        asyncio.get_event_loop().create_task(self._finish_pending())
                    seen = None
            except Exception as e:  # noqa: BLE001
                decky.logger.warning(f"торгівля: {e!r}")
            await asyncio.sleep(3)

    async def _finish_pending(self):
        """Фільтр поміняли під час гри — перемкнути його в конфігу гри, щойно вона закрилась."""
        await asyncio.sleep(3)                                   # гра дописує свій конфіг на виході
        try:
            r = await _run(P.finish_pending)
            if r:
                decky.logger.info("фільтр у грі перемкнено після закриття гри")
                self.now_c = None
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"перемикання фільтра після гри: {e!r}")

    async def _trade_alert(self, who, tr):
        where = _t("вкладка «{tab}», {x}:{y}", tab=tr["tab"], x=tr["x"], y=tr["y"]) if tr.get("tab") else ""
        note = {"title": _t("Покупець: {who}", who=who), "big": tr["price"], "verdict": "good",
                "lines": [x for x in (tr["item"], where) if x]}
        if not await self._note(note, secs=15):
            await decky.emit("p2c_trade", {"who": who, **tr})

    async def _clip_loop(self):
        script = os.path.join(os.path.dirname(P.__file__), "clipwatch.py")
        self.clip_fails = 0
        while True:
            try:
                st = await _run(self._item_settings)
                want = st.get("enabled") and await _run(P.game_running)
                proc = getattr(self, "clip", None)
                if want and proc is None:
                    env = {k: v for k, v in os.environ.items() if not k.startswith(("LD_", "PYTHON"))}
                    self.clip = await asyncio.create_subprocess_exec(
                        "/usr/bin/python3", "-I", script, ":0", stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL, env=env)
                    asyncio.get_event_loop().create_task(self._clip_read(self.clip))
                elif not want and proc is not None:
                    proc.terminate()
                    self.clip = None
            except Exception as e:  # noqa: BLE001
                decky.logger.warning(f"сторож буфера: {e!r}")
            # падає по колу (немає :0) — рідше: 5 → 60 с
            await asyncio.sleep(min(60, 5 * (1 + getattr(self, "clip_fails", 0))))

    async def _clip_read(self, proc):
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if "item" in msg:
                    try:
                        res = await _run(self._on_item, msg["item"])
                        if res:
                            note = {"title": res.get("title") or "", "verdict": res.get("verdict"),
                                    "lines": list(res.get("lines") or [])[:3]}
                            self.way_note = (msg["item"], note)    # ціна цього ж вейстоуна доповнить картку
                            if not await self._note(note):
                                await decky.emit("p2c_item", res)
                    except Exception as e:  # noqa: BLE001
                        decky.logger.warning(f"оцінка предмета: {e!r}")
                    if (await _run(self._item_settings)).get("price", True):
                        self.price_text = msg["item"]          # ціну рахуємо окремо: вердикт наступного не чекає
                        if not getattr(self, "price_busy", False):
                            asyncio.get_event_loop().create_task(self._price_worker())
                elif msg.get("ready"):
                    self.clip_fails = 0
                elif msg.get("error"):
                    decky.logger.warning(f"сторож буфера: {msg['error']}")
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"сторож буфера (читання): {e!r}")
        finally:
            await self._reap(proc)               # без сиріт: нечитаний сторож повис би на print
            if proc.returncode not in (None, 0, -15):
                self.clip_fails = getattr(self, "clip_fails", 0) + 1
            if proc.returncode is not None:
                decky.logger.info(f"сторож буфера завершився з кодом {proc.returncode}")
            if getattr(self, "clip", None) is proc:
                self.clip = None                 # цикл перезапустить

    async def _main(self):
        decky.logger.info("PoE2 Companion запущено")
        I18N.set_lang((await _run(P.load_json, os.path.join(P.DATA, "lang.json"), {}) or {}).get("lang", "uk"))
        self.clip = None
        self.clip_task = asyncio.get_event_loop().create_task(self._clip_loop())
        self.ovl = None
        self.ovl_task = asyncio.get_event_loop().create_task(self._ovl_loop())
        self.trade_task = asyncio.get_event_loop().create_task(self._trade_loop())
        self.keyw = None
        self.key_task = asyncio.get_event_loop().create_task(self._key_loop())
        try:
            r = await _run(P.migrate_filter_name)
            if r and r not in ("later", "renamed"):
                decky.logger.info(f"фільтр Decky перейменовано на «{r}»")
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"міграція назви фільтра: {e!r}")

    def _version(self):
        v = getattr(decky, "DECKY_PLUGIN_VERSION", None)
        if v:
            return str(v)
        pj = os.path.join(getattr(decky, "DECKY_PLUGIN_DIR", os.path.dirname(os.path.abspath(__file__))), "package.json")
        return str((P.load_json(pj, {}) or {}).get("version") or "0")

    async def check_update(self):
        """Кнопка «Перевірити оновлення»: найсвіжіший реліз на GitHub проти встановленої версії."""
        try:
            cur = await _run(self._version)
            rel = await _run(P.latest_release)
            return _ok(current=cur, newer=P.ver_tuple(rel["version"]) > P.ver_tuple(cur), **rel)
        except Exception as e:  # noqa: BLE001
            return _err(e)

    async def set_lang(self, lang):
        """Мова інтерфейсу Steam із фронтенду: uk — українська, решта — англійська. Зберігаємо для фонових тостів."""
        code = I18N.set_lang(lang)
        try:
            await _run(P.save_json, os.path.join(P.DATA, "lang.json"), {"lang": code})
        except Exception:  # noqa: BLE001
            pass
        self.now_c = None
        self.ovl_last = None
        ev = getattr(self, "ovl_wake", None)
        if ev:
            ev.set()                              # перемалювати оверлей новою мовою одразу
        return _ok(lang=code)

    async def _unload(self):
        self._key_stop()
        for name in ("clip_task", "ovl_task", "key_task", "trade_task"):
            t = getattr(self, name, None)
            if t:
                t.cancel()
        self._ovl_stop()
        proc = getattr(self, "clip", None)
        if proc is not None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass

    async def _uninstall(self):
        # Decky кличе це й при ОНОВЛЕННІ плагіна — налаштування (який фільтр, білди з сайтів) не чіпаємо
        pass
