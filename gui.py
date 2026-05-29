"""Tkinter desktop GUI for the League enemy-item tracker.

Layout: an input row (Riot ID, region, API key, match count, queue) on top, a
results table in the middle, and a summary line at the bottom. All network work
happens on a background thread; results are marshalled back to the UI thread
through a queue so the window never freezes.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import ttk
from typing import List

import analyzer
import config
from ddragon import DataDragon
from riot_api import (
    PLATFORM_LABELS,
    QUEUE_LABELS,
    RiotApiClient,
    RiotApiError,
    parse_riot_id,
)

TANK_TAG = "tank"          # Treeview row tag for "went tanky"
SHIELD = "\U0001F6E1"      # 🛡 prefix marking a tank item


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("League Enemy Item Tracker")
        self.geometry("960x560")
        self.minsize(820, 460)

        self.cfg = config.load()
        self._msg_queue: "queue.Queue[tuple]" = queue.Queue()
        self._worker: threading.Thread | None = None

        self._build_inputs()
        self._build_table()
        self._build_statusbar()

        # Poll the worker->UI message queue ~20x/sec.
        self.after(50, self._drain_queue)

    # -- UI construction ---------------------------------------------------
    def _build_inputs(self) -> None:
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="x")

        # Row 0: Riot ID + Region
        ttk.Label(frm, text="Riot ID (Name#TAG):").grid(row=0, column=0, sticky="w")
        self.var_riot = tk.StringVar(value=self.cfg.get("riot_id", ""))
        ttk.Entry(frm, textvariable=self.var_riot, width=28).grid(row=0, column=1, padx=6, sticky="w")

        ttk.Label(frm, text="Region:").grid(row=0, column=2, sticky="e")
        self.var_region = tk.StringVar()
        region_box = ttk.Combobox(
            frm, textvariable=self.var_region, values=list(PLATFORM_LABELS.keys()),
            state="readonly", width=14,
        )
        region_box.grid(row=0, column=3, padx=6, sticky="w")
        region_box.set(self._label_for_platform(self.cfg.get("platform", "euw1")))

        # Row 1: API key
        ttk.Label(frm, text="Riot API key:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.var_key = tk.StringVar(value=self.cfg.get("api_key", ""))
        self.entry_key = ttk.Entry(frm, textvariable=self.var_key, width=46, show="*")
        self.entry_key.grid(row=1, column=1, columnspan=2, padx=6, sticky="w", pady=(8, 0))
        self.var_show_key = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            frm, text="show", variable=self.var_show_key, command=self._toggle_key
        ).grid(row=1, column=3, sticky="w", pady=(8, 0))

        # Row 2: match count + queue + analyze button
        ttk.Label(frm, text="Matches:").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.var_count = tk.IntVar(value=int(self.cfg.get("match_count", 10)))
        ttk.Spinbox(frm, from_=1, to=50, textvariable=self.var_count, width=5).grid(
            row=2, column=1, sticky="w", padx=6, pady=(8, 0)
        )

        ttk.Label(frm, text="Queue:").grid(row=2, column=2, sticky="e", pady=(8, 0))
        self.var_queue = tk.StringVar(value=self.cfg.get("queue", "All"))
        ttk.Combobox(
            frm, textvariable=self.var_queue, values=list(QUEUE_LABELS.keys()),
            state="readonly", width=14,
        ).grid(row=2, column=3, padx=6, sticky="w", pady=(8, 0))

        self.var_lane_only = tk.BooleanVar(value=bool(self.cfg.get("lane_only", True)))
        ttk.Checkbutton(
            frm, text="Lane opponent only", variable=self.var_lane_only
        ).grid(row=2, column=4, sticky="w", padx=(14, 0), pady=(8, 0))

        self.btn_analyze = ttk.Button(frm, text="Analyze", command=self._on_analyze)
        self.btn_analyze.grid(row=0, column=4, rowspan=2, padx=(14, 0), sticky="nsew")

        ttk.Label(
            frm,
            text="Get a free key at developer.riotgames.com (it expires every 24h). "
                 "This never uses your account login.",
            foreground="#666",
        ).grid(row=3, column=0, columnspan=5, sticky="w", pady=(8, 0))

    def _build_table(self) -> None:
        container = ttk.Frame(self, padding=(10, 0))
        container.pack(fill="both", expand=True)

        cols = ("match", "you", "role", "champion", "riot_id", "item1", "item2", "tanks")
        headings = {
            "match": "Match", "you": "You played", "role": "Role",
            "champion": "Enemy Champ", "riot_id": "Riot ID",
            "item1": "1st item", "item2": "2nd item", "tanks": "Tank items",
        }
        widths = {"match": 55, "you": 110, "role": 65, "champion": 110,
                  "riot_id": 140, "item1": 180, "item2": 180, "tanks": 70}

        self.tree = ttk.Treeview(container, columns=cols, show="headings", height=14)
        for c in cols:
            self.tree.heading(c, text=headings[c])
            self.tree.column(c, width=widths[c], anchor="w")
        self.tree.column("tanks", anchor="center")
        # Highlight rows where the enemy opened tanky.
        self.tree.tag_configure(TANK_TAG, background="#e6f0ff")

        vsb = ttk.Scrollbar(container, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

    def _build_statusbar(self) -> None:
        bar = ttk.Frame(self, padding=(10, 6))
        bar.pack(fill="x")
        self.var_status = tk.StringVar(value="Enter your Riot ID + API key and click Analyze.")
        ttk.Label(bar, textvariable=self.var_status).pack(side="left")
        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=160)
        self.progress.pack(side="right")

    # -- small UI helpers --------------------------------------------------
    def _toggle_key(self) -> None:
        self.entry_key.configure(show="" if self.var_show_key.get() else "*")

    @staticmethod
    def _label_for_platform(platform: str) -> str:
        for label, code in PLATFORM_LABELS.items():
            if code == platform:
                return label
        return "EUW (euw1)"

    def _set_busy(self, busy: bool) -> None:
        self.btn_analyze.configure(state="disabled" if busy else "normal")
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    # -- actions -----------------------------------------------------------
    def _on_analyze(self) -> None:
        if self._worker and self._worker.is_alive():
            return  # already running

        platform = PLATFORM_LABELS.get(self.var_region.get(), "euw1")
        queue_label = self.var_queue.get()
        params = {
            "riot_id": self.var_riot.get().strip(),
            "api_key": self.var_key.get().strip(),
            "platform": platform,
            "match_count": int(self.var_count.get()),
            "queue": QUEUE_LABELS.get(queue_label),
            "lane_only": bool(self.var_lane_only.get()),
        }

        # Persist inputs for next launch.
        config.save({
            "api_key": params["api_key"], "riot_id": params["riot_id"],
            "platform": platform, "match_count": params["match_count"],
            "queue": queue_label, "lane_only": params["lane_only"],
        })

        # Clear previous results.
        self.tree.delete(*self.tree.get_children())
        self._set_busy(True)
        self.var_status.set("Loading item data and resolving Riot ID...")

        self._worker = threading.Thread(target=self._run_analysis, args=(params,), daemon=True)
        self._worker.start()

    # -- background work ---------------------------------------------------
    def _run_analysis(self, params: dict) -> None:
        """Runs on a worker thread. Communicates only via self._msg_queue."""
        try:
            game_name, tag_line = parse_riot_id(params["riot_id"])
            client = RiotApiClient(params["api_key"], params["platform"])

            dd = DataDragon()
            dd.load()
            self._post("status", f"Item data: patch {dd.version}. Resolving account...")

            puuid = client.get_puuid(game_name, tag_line)
            self._post("status", "Fetching match list...")
            match_ids = client.get_match_ids(puuid, params["match_count"], params["queue"])

            if not match_ids:
                self._post("status", "No matches found for that Riot ID / queue.")
                self._post("done", [])
                return

            results: List[analyzer.MatchResult] = []
            for i, mid in enumerate(match_ids, start=1):
                self._post("status", f"Analyzing match {i}/{len(match_ids)} ({mid})...")
                match = client.get_match(mid)
                timeline = client.get_timeline(mid)
                result = analyzer.analyze_match(
                    match, timeline, puuid, dd, lane_only=params["lane_only"]
                )
                results.append(result)
                self._post("match", result)

            self._post("done", results)

        except (RiotApiError, ValueError) as exc:
            self._post("error", str(exc))
        except Exception as exc:  # noqa: BLE001 - surface anything unexpected
            self._post("error", f"Unexpected error: {exc}")

    def _post(self, kind: str, payload) -> None:
        self._msg_queue.put((kind, payload))

    # -- UI-thread queue drain --------------------------------------------
    def _drain_queue(self) -> None:
        try:
            while True:
                kind, payload = self._msg_queue.get_nowait()
                if kind == "status":
                    self.var_status.set(payload)
                elif kind == "match":
                    self._add_match_rows(payload)
                elif kind == "done":
                    self._finish(payload)
                elif kind == "error":
                    self._set_busy(False)
                    self.var_status.set(f"Error: {payload}")
        except queue.Empty:
            pass
        self.after(50, self._drain_queue)

    def _add_match_rows(self, result: "analyzer.MatchResult") -> None:
        short_id = str(result.match_id).split("_")[-1][-6:]
        for enemy in result.enemies:
            names = [self._fmt_item(it) for it in enemy.items]
            item1 = names[0] if len(names) > 0 else "-"
            item2 = names[1] if len(names) > 1 else "-"
            tags = (TANK_TAG,) if enemy.is_tanky_start else ()
            self.tree.insert(
                "", "end",
                values=(short_id, result.my_champion, enemy.position or "-",
                        enemy.champion, enemy.riot_id, item1, item2,
                        f"{enemy.tank_count}/{len(enemy.items)}"),
                tags=tags,
            )

    @staticmethod
    def _fmt_item(item: "analyzer.ItemInfo") -> str:
        return f"{SHIELD} {item.name}" if item.is_tank else item.name

    def _finish(self, results: list) -> None:
        self._set_busy(False)
        s = analyzer.summarize(results)
        if not s.total_enemies:
            self.var_status.set("Done. No enemy item data to summarize.")
            return
        self.var_status.set(
            f"Done. {s.total_enemies} enemies across {len(results)} matches | "
            f"{s.pct_enemies_going_tank:.0f}% opened with a tank item | "
            f"{s.total_tank_items}/{s.total_items_seen} first-two items were tanky "
            f"({s.pct_items_tank:.0f}%)."
        )


def main() -> None:
    App().mainloop()


if __name__ == "__main__":
    main()
