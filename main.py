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

    def _now_state(self):
        """Стан гри для картки «Зараз у грі» і панелі поверх гри (кеш 2 с — обидва питають часто)."""
        c = getattr(self, "now_c", None)
        if c and time.time() - c[0] < 2:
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
            st.pop("whispers", None)
            st.update(found=True, running=True)
        self.now_c = (time.time(), st)
        return st

    async def client_state(self):
        try:
            return _ok(**await _run(self._now_state))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    # ---------------- панель поверх гри (gamescope external overlay, окремий процес)

    def _ovl_settings(self):
        st = P.load_json(os.path.join(P.DATA, "overlay.json"), {}) or {}
        st.setdefault("enabled", True)
        st.setdefault("pos", "left")
        st.setdefault("scale", 1.0)
        st.setdefault("top", True)            # інакше з увімкненим лічильником FPS панелі не видно
        return st

    async def overlay_settings(self):
        st = self._ovl_settings()
        st["running"] = bool(getattr(self, "ovl", None))
        st["perf"] = await _run(self._perf_overlay_on)
        return _ok(**st)

    async def set_overlay(self, key, value):
        st = self._ovl_settings()
        if key in ("enabled", "top"):
            st[key] = bool(value)
        elif key == "pos" and value in ("left", "right"):
            st[key] = value
        elif key == "scale" and isinstance(value, (int, float)) and 0.5 <= value <= 2:
            st[key] = float(value)
        else:
            return _err("невідоме налаштування")
        P.save_json(os.path.join(P.DATA, "overlay.json"), st)
        self.ovl_last = None                      # перемалювати одразу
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

    def _focused_app(self):
        m = re.search(r"=\s*(\d+)", self._x0(["xprop", "-root", "GAMESCOPE_FOCUSED_APP"]))
        return int(m.group(1)) if m else None

    async def _ovl_loop(self):
        script = os.path.join(os.path.dirname(P.__file__), "overlay.py")
        while True:
            try:
                cfg = await _run(self._ovl_settings)
                running = cfg.get("enabled") and await _run(P.game_running)
                proc = getattr(self, "ovl", None)
                if proc is not None and proc.returncode is not None:
                    self.ovl = proc = None                       # впав — перезапустимо
                if running and proc is None:
                    env = {k: v for k, v in os.environ.items() if not k.startswith(("LD_", "PYTHON"))}
                    env["DISPLAY"] = ":0"
                    self.ovl = await asyncio.create_subprocess_exec(
                        "/usr/bin/python3", "-I", script, stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, env=env)
                    self.ovl_last = None
                elif not running and proc is not None:
                    try:
                        proc.stdin.close()
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        proc.terminate()
                    except ProcessLookupError:
                        pass
                    self.ovl = None
                if running and self.ovl is not None:
                    st = await _run(self._now_state)
                    title, lines = P.overlay_view(st)
                    focus = await _run(self._focused_app)
                    show = bool(title or lines) and (focus is None or focus == int(P.APPID))
                    msg = {"title": title, "lines": lines, "show": show, "pos": cfg.get("pos", "left"),
                           "scale": float(cfg.get("scale") or 1.0), "top": bool(cfg.get("top"))}
                    if msg != getattr(self, "ovl_last", None):
                        self.ovl.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
                        await self.ovl.stdin.drain()
                        self.ovl_last = msg
            except Exception as e:  # noqa: BLE001
                decky.logger.warning(f"панель поверх гри: {e!r}")
                bad, self.ovl = getattr(self, "ovl", None), None
                if bad is not None and bad.returncode is None:
                    try:
                        bad.terminate()                          # не лишати сироту з порожнім каналом
                    except ProcessLookupError:
                        pass
            await asyncio.sleep(3)

    async def prices(self, kind="Currency"):
        try:
            return _ok(**await _run(P.prices, kind))
        except Exception as e:  # noqa: BLE001
            return _err(e)

    # ---------------- порівняння предметів (Ctrl+C у грі → сторож буфера → вердикт поверх гри)

    def _item_settings(self):
        return P.load_json(os.path.join(P.DATA, "items.json"), {}) or {}

    async def item_settings(self):
        st = self._item_settings()
        st.pop("l4_backup", None)
        st["last"] = getattr(self, "last_item", None)
        st["last_price"] = getattr(self, "last_price", None)
        st.setdefault("price", True)
        st["watching"] = bool(getattr(self, "clip", None))
        st["seen_items"] = getattr(self, "seen_items", 0)
        return _ok(**st)

    async def set_item_compare(self, on):
        st = self._item_settings()
        st["enabled"] = bool(on)
        P.save_json(os.path.join(P.DATA, "items.json"), st)
        return _ok(enabled=st["enabled"])

    async def set_price_check(self, on):
        st = self._item_settings()
        st["price"] = bool(on)
        P.save_json(os.path.join(P.DATA, "items.json"), st)
        return _ok(price=st["price"])

    async def l4_backup(self, data=None):
        """Резервна копія прив'язки L4 до нашої зміни (для «Прибрати»)."""
        st = self._item_settings()
        if data is not None:
            if not st.get("l4_backup"):
                st["l4_backup"] = data
            P.save_json(os.path.join(P.DATA, "items.json"), st)
        return _ok(backup=st.get("l4_backup"))

    async def l4_set_state(self, bound):
        st = self._item_settings()
        st["l4"] = bool(bound)
        st["enabled"] = bool(bound)              # без L4 буфер не читаємо (приватність)
        if not bound:
            st.pop("l4_backup", None)
        P.save_json(os.path.join(P.DATA, "items.json"), st)
        return _ok()

    def _active_build(self, char):
        """Білд для порівняння: етап під рівень (свого класу), інакше найсвіжіший білд цього класу."""
        docs = P.locate()["docs"]
        stage = P.stage_for(char.get("level"), docs, char.get("cls"))
        files = [stage["file"]] if stage else []
        if not files:
            for b in P.list_builds(docs):
                base = (b.get("base") or "").lower()
                if not char.get("cls") or not base or base == str(char.get("cls")).lower():
                    files.append(b["file"])
                    break
        if not files:
            return None, ""
        try:
            data = P.load_json(os.path.join(P.builds_dir(docs), files[0]), None)
        except Exception:  # noqa: BLE001
            data = None
        return (data if isinstance(data, dict) else None), files[0]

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
        res["title"] = item.get("name") or item.get("base") or "Предмет"
        res["t"] = int(time.time())
        self.last_price = res
        if res.get("ok"):
            self.price_c = (key, res)
            if res.get("ex"):
                self.price_log = (getattr(self, "price_log", []) + [(time.time(), float(res["ex"]))])[-300:]
        return res

    def _on_item(self, text):
        self.seen_items = getattr(self, "seen_items", 0) + 1
        loc = P.locate()
        char = {}
        if loc["client"]:
            char = P.parse_client(P.session_lines(P.tail_lines(P.client_source(loc["client"]), 256 << 10)))
        item = IT.parse_item(text)
        build, bfile = self._active_build(char)
        res = IT.evaluate(item, build, char.get("level"))
        res["build"] = os.path.splitext(bfile)[0] if bfile else ""
        res["t"] = int(time.time())
        self.last_item = res
        return res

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
                        await decky.emit("p2c_item", res)
                    except Exception as e:  # noqa: BLE001
                        decky.logger.warning(f"оцінка предмета: {e!r}")
                    if self._item_settings().get("price", True):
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
            if proc.returncode is None:
                try:
                    proc.terminate()             # без сиріт: нечитаний сторож повис би на print
                except ProcessLookupError:
                    pass
            else:
                self.clip_fails = getattr(self, "clip_fails", 0) + 1
                decky.logger.info(f"сторож буфера завершився з кодом {proc.returncode}")
            if getattr(self, "clip", None) is proc:
                self.clip = None                 # цикл перезапустить

    async def _main(self):
        decky.logger.info("PoE2 Companion запущено")
        self.clip = None
        self.clip_task = asyncio.get_event_loop().create_task(self._clip_loop())
        self.ovl = None
        self.ovl_task = asyncio.get_event_loop().create_task(self._ovl_loop())
        try:
            r = await _run(P.migrate_filter_name)
            if r and r not in ("later", "renamed"):
                decky.logger.info(f"фільтр Decky перейменовано на «{r}»")
        except Exception as e:  # noqa: BLE001
            decky.logger.warning(f"міграція назви фільтра: {e!r}")

    async def _unload(self):
        for name in ("clip_task", "ovl_task"):
            t = getattr(self, name, None)
            if t:
                t.cancel()
        ov = getattr(self, "ovl", None)
        if ov is not None:
            try:
                ov.terminate()
            except ProcessLookupError:
                pass
        proc = getattr(self, "clip", None)
        if proc is not None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass

    async def _uninstall(self):
        # Decky кличе це й при ОНОВЛЕННІ плагіна — налаштування (який фільтр, білди з сайтів) не чіпаємо
        pass
