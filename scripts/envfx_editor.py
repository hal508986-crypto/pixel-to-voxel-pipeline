"""weather v1 を保持したまま基本項目を編集するローカル環境エディタ。"""

from __future__ import annotations

import argparse
import copy
import subprocess
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from scripts.envfx_editor_data import (
    ENVIRONMENTS,
    STATE_FIELDS,
    EnvironmentDocuments,
    apply_initial_form,
    apply_weather_edits,
    append_transition,
    checked_number,
    document_fingerprint,
    format_number,
    load_documents,
    save_bundle,
    state_values,
)
from scripts.envfx_editor_validate import ValidationPreviewSession, validate_with_viewers


class EnvironmentEditor:
    """weather v1 の主要値だけを編集するTk標準UI。"""

    def __init__(self, root: tk.Tk, preset_path: str | Path | None = None):
        self.root = root
        self.root.title("環境設定エディタ | Environment FX E8.3")
        self.root.geometry("1060x760")
        self.root.minsize(880, 640)
        self.documents: EnvironmentDocuments | None = None
        self.weather: dict | None = None
        self.transition_index: int | None = None
        self.transition_baseline: dict | None = None
        self.initial_baseline: dict[str, float] = {}
        self.validated_fingerprint: str | None = None
        self.validation_previews = ValidationPreviewSession()
        self.status = tk.StringVar(value="presetを開いてください")
        self.environment = tk.StringVar(value="outdoor")
        self.initial_vars = {key: tk.StringVar(value="0") for key in STATE_FIELDS}
        self.transition_vars = {key: tk.StringVar(value="0") for key in STATE_FIELDS}
        self.transition_time = tk.StringVar(value="0")
        self.transition_duration = tk.StringVar(value="0")
        self._build_ui()
        if preset_path:
            self.open_preset(Path(preset_path))

    def _build_ui(self):
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("TFrame", background="#f3f5f2")
        style.configure("Panel.TFrame", background="#ffffff")
        style.configure("Header.TLabel", background="#263c35", foreground="#ffffff", font=("Yu Gothic UI", 19, "bold"))
        style.configure("Subhead.TLabel", background="#263c35", foreground="#d8e4dc", font=("Yu Gothic UI", 10))
        style.configure("Section.TLabel", background="#ffffff", foreground="#24312b", font=("Yu Gothic UI", 12, "bold"))
        style.configure("Body.TLabel", background="#ffffff", foreground="#26322c", font=("Yu Gothic UI", 10))
        style.configure("Muted.TLabel", background="#ffffff", foreground="#53635b", font=("Yu Gothic UI", 9))
        style.configure("TButton", font=("Yu Gothic UI", 10), padding=(12, 7))
        style.configure("Accent.TButton", background="#315e4b", foreground="#ffffff", font=("Yu Gothic UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#244b39"), ("disabled", "#aebbb3")])
        style.configure("TEntry", padding=5)
        self.root.configure(background="#f3f5f2")

        header = ttk.Frame(self.root, padding=(16, 10), style="Panel.TFrame")
        header.pack(fill="x", padx=12, pady=(10, 5))
        banner = tk.Frame(header, bg="#263c35")
        banner.pack(fill="x")
        ttk.Label(banner, text="環境設定エディタ", style="Header.TLabel", padding=(14, 7, 14, 0)).pack(anchor="w")
        ttk.Label(banner, text="weather v1 を編集し、3D / HD-2D で検証", style="Subhead.TLabel", padding=(16, 0, 14, 7)).pack(anchor="w")
        top_actions = ttk.Frame(header, style="Panel.TFrame")
        top_actions.pack(fill="x", pady=(10, 0))
        ttk.Button(top_actions, text="presetを開く", command=self.choose_preset).pack(side="left")
        self.source_label = ttk.Label(top_actions, text="入力 preset: 未選択", style="Muted.TLabel")
        self.source_label.pack(side="left", padx=12)

        body = ttk.Frame(self.root, padding=(12, 5, 12, 5))
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, padding=16, style="Panel.TFrame")
        left.pack(side="left", fill="both", expand=True, padx=(0, 7))
        right = ttk.Frame(body, padding=16, style="Panel.TFrame")
        right.pack(side="left", fill="both", expand=True, padx=(7, 0))

        ttk.Label(left, text="環境区分", style="Section.TLabel").pack(anchor="w")
        ttk.Label(left, text="weather v1 が受け付ける区分です。", style="Muted.TLabel").pack(anchor="w", pady=(2, 7))
        self.environment_box = ttk.Combobox(left, textvariable=self.environment, values=ENVIRONMENTS, state="readonly", width=24)
        self.environment_box.pack(anchor="w", pady=(0, 16))
        ttk.Label(left, text="初期天候", style="Section.TLabel").pack(anchor="w")
        ttk.Label(left, text="未変更の値は元データを保持し、編集した項目だけ出力します。", style="Muted.TLabel", wraplength=440).pack(anchor="w", pady=(2, 5))
        self._state_fields(left, self.initial_vars)
        support = ttk.LabelFrame(left, text="描画経路の対応範囲", padding=10)
        support.pack(fill="x", pady=(20, 0))
        ttk.Label(support, text="3D: 雨・雪・霧・風・気温と地表/遮蔽sidecarを既存ローダーで読む", wraplength=450).pack(anchor="w")
        ttk.Label(support, text="HD-2D P5 Field: weather v1を読み、霧のみ描画。雨・雪・風・地表効果は no-op", wraplength=450).pack(anchor="w", pady=(4, 0))
        ttk.Label(support, text="環境区分・気温は設定として保持。単独で描画効果を追加しません。", wraplength=450).pack(anchor="w", pady=(4, 0))

        ttk.Label(right, text="既存の遷移", style="Section.TLabel").pack(anchor="w")
        ttk.Label(right, text="時刻・長さ・遷移先を調整。preset名と未編集値は保持します。", style="Muted.TLabel", wraplength=450).pack(anchor="w", pady=(2, 5))
        list_frame = ttk.Frame(right, style="Panel.TFrame")
        list_frame.pack(fill="x")
        self.transitions = tk.Listbox(list_frame, height=4, exportselection=False, font=("Consolas", 10), activestyle="dotbox")
        self.transitions.pack(side="left", fill="x", expand=True)
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.transitions.yview)
        scroll.pack(side="right", fill="y")
        self.transitions.configure(yscrollcommand=scroll.set)
        self.transitions.bind("<<ListboxSelect>>", self._transition_selected)
        time_row = ttk.Frame(right, style="Panel.TFrame")
        time_row.pack(fill="x", pady=(10, 12))
        self._labeled_entry(time_row, "時刻 (秒)", self.transition_time, 0)
        self._labeled_entry(time_row, "遷移時間 (秒)", self.transition_duration, 1)
        self._state_fields(right, self.transition_vars, title="遷移先")
        transition_actions = ttk.Frame(right, style="Panel.TFrame")
        transition_actions.pack(fill="x", pady=(10, 0))
        self.apply_transition_button = ttk.Button(transition_actions, text="選択中の遷移に反映", command=self._commit_transition)
        self.apply_transition_button.pack(side="left")
        ttk.Button(transition_actions, text="遷移を追加", command=self.add_transition).pack(side="left", padx=(8, 0))
        ttk.Label(right, text="既存遷移を編集し、初期値を使った基本遷移を追加できます。高度なweather構成は元の値を残します。", style="Muted.TLabel", wraplength=450).pack(anchor="w", pady=(16, 0))

        footer = ttk.Frame(self.root, padding=(12, 6, 12, 8), style="Panel.TFrame")
        footer.pack(fill="x", padx=12, pady=(0, 10))
        self.validate_button = ttk.Button(footer, text="3D / HD-2D で検証", style="Accent.TButton", command=self.validate)
        self.validate_button.pack(side="left")
        self.save_button = ttk.Button(footer, text="別名で保存…", command=self.save)
        self.save_button.pack(side="left", padx=(8, 14))
        self.preview_3d_button = ttk.Button(footer, text="3D画像を開く", command=lambda: self.open_preview("3d"))
        self.preview_3d_button.pack(side="left", padx=(0, 6))
        self.preview_hybrid_button = ttk.Button(footer, text="HD-2D画像を開く", command=lambda: self.open_preview("hybrid"))
        self.preview_hybrid_button.pack(side="left", padx=(0, 10))
        self.status_label = ttk.Label(footer, textvariable=self.status, style="Muted.TLabel", wraplength=610)
        self.status_label.pack(side="left", fill="x", expand=True)
        self.save_button.state(["disabled"])
        self.preview_3d_button.state(["disabled"])
        self.preview_hybrid_button.state(["disabled"])
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    @staticmethod
    def _labeled_entry(parent, title, variable, column):
        block = ttk.Frame(parent, style="Panel.TFrame")
        block.grid(row=0, column=column, sticky="ew", padx=(0, 12))
        parent.columnconfigure(column, weight=1)
        ttk.Label(block, text=title, style="Muted.TLabel").pack(anchor="w")
        ttk.Entry(block, textvariable=variable, width=12).pack(fill="x", pady=(3, 0))

    def _state_fields(self, parent, variables, title=None):
        if title:
            ttk.Label(parent, text=title, style="Section.TLabel").pack(anchor="w")
        grid = ttk.Frame(parent, style="Panel.TFrame")
        grid.pack(fill="x")
        for index, (key, (_, _, label)) in enumerate(STATE_FIELDS.items()):
            row, column = divmod(index, 2)
            block = ttk.Frame(grid, style="Panel.TFrame")
            block.grid(row=row, column=column, sticky="ew", padx=(0, 12), pady=5)
            grid.columnconfigure(column, weight=1)
            ttk.Label(block, text=label, style="Body.TLabel").pack(anchor="w")
            ttk.Entry(block, textvariable=variables[key], width=14).pack(fill="x", pady=(3, 0))

    def choose_preset(self):
        selected = filedialog.askopenfilename(
            title="E8.1 preset v1 を選択",
            initialdir=str(Path("configs/envfx/presets").resolve()),
            filetypes=(("環境 preset", "*.envpreset.json"), ("JSON", "*.json")),
        )
        if selected:
            self.open_preset(Path(selected))

    def open_preset(self, path: Path):
        try:
            self.documents = load_documents(path)
            self.weather = copy.deepcopy(self.documents.weather)
            self.validation_previews.close()
            self.environment.set(self.weather.get("environment", "outdoor"))
            self.initial_baseline = state_values(self.weather, self.weather.get("initial"))
            for key, value in self.initial_baseline.items():
                self.initial_vars[key].set(format_number(value))
            self.source_label.configure(text=f"入力 preset: {path.name}  →  {self.documents.weather_path.name}")
            self.transitions.delete(0, tk.END)
            for index, item in enumerate(self.weather.get("transitions", [])):
                target = item.get("target", {})
                target_name = target if isinstance(target, str) else "直接指定"
                self.transitions.insert(tk.END, f"{index + 1:02d}  t={item.get('time', '?')}s  {target_name}")
            self.transition_index = None
            self.transition_baseline = None
            if self.transitions.size():
                self.transitions.selection_set(0)
                self._load_transition(0)
            self.validated_fingerprint = None
            self.save_button.state(["disabled"])
            self.preview_3d_button.state(["disabled"])
            self.preview_hybrid_button.state(["disabled"])
            self.status.set(f"読み込みました: {path}")
        except (OSError, ValueError) as exc:
            messagebox.showerror("presetを開けません", str(exc), parent=self.root)
            self.status.set("読み込みに失敗しました。入力ファイルを確認してください。")

    def _transition_selected(self, _event=None):
        selected = self.transitions.curselection()
        if not selected:
            return
        index = selected[0]
        if self.transition_index is not None and index != self.transition_index:
            try:
                self._commit_transition(show_status=False)
            except ValueError as exc:
                self.transitions.selection_clear(0, tk.END)
                self.transitions.selection_set(self.transition_index)
                messagebox.showerror("遷移の入力を確認", str(exc), parent=self.root)
                self.status.set("入力に問題があるため、遷移の選択を戻しました。値を確認してください。")
                return
        self._load_transition(index)

    def _load_transition(self, index: int):
        transitions = self.weather.get("transitions", [])
        if not 0 <= index < len(transitions):
            return
        transition = transitions[index]
        self.transition_index = index
        self.transition_baseline = copy.deepcopy(transition)
        self.transition_time.set(str(transition.get("time", 0)))
        self.transition_duration.set(str(transition.get("duration", 0)))
        values = state_values(self.weather, transition.get("target"))
        for key, value in values.items():
            self.transition_vars[key].set(format_number(value))

    def _entered_state(self, variables, baseline):
        values = {}
        for key, variable in variables.items():
            value = checked_number(key, variable.get())
            if value != baseline.get(key, 0.0):
                values[key] = value
        return values

    def _commit_transition(self, show_status=True):
        if self.transition_index is None or self.transition_baseline is None:
            return
        try:
            baseline_state = state_values(self.weather, self.transition_baseline.get("target"))
            updates = {
                "time": self.transition_time.get(),
                "duration": self.transition_duration.get(),
                "state": self._entered_state(self.transition_vars, baseline_state),
            }
            baseline = self.transition_baseline
            changed = {}
            for key in ("time", "duration"):
                try:
                    entered = float(updates[key])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"遷移の{key}は数値で入力してください。") from exc
                if float(baseline.get(key, 0)) != entered:
                    changed[key] = entered
            if updates["state"]:
                changed["state"] = updates["state"]
            if changed:
                self.weather = apply_weather_edits(
                    self.weather,
                    transition_index=self.transition_index,
                    transition_updates=changed,
                )
                self.transition_baseline = copy.deepcopy(self.weather["transitions"][self.transition_index])
                if show_status:
                    self.validated_fingerprint = None
                    self.save_button.state(["disabled"])
                    self.status.set("遷移の変更を作業中の設定に反映しました。検証後に保存できます。")
        except ValueError as exc:
            if show_status:
                messagebox.showerror("遷移の入力を確認", str(exc), parent=self.root)
            raise

    def add_transition(self):
        if self.weather is None:
            return
        try:
            self._commit_transition(show_status=False)
            transitions = self.weather.get("transitions", [])
            next_time = float(transitions[-1]["time"]) + 10 if transitions else 10
            self.weather = append_transition(self.weather, time_sec=next_time, duration_sec=5)
            index = len(self.weather["transitions"]) - 1
            self.transitions.insert(tk.END, f"{index + 1:02d}  t={next_time:g}s  初期値から追加")
            self.transitions.selection_clear(0, tk.END)
            self.transitions.selection_set(index)
            self.transitions.see(index)
            self._load_transition(index)
            self.validated_fingerprint = None
            self.save_button.state(["disabled"])
            self.status.set("初期値を遷移先にした基本遷移を追加しました。値を編集して検証してください。")
        except (ValueError, KeyError) as exc:
            messagebox.showerror("遷移を追加できません", str(exc), parent=self.root)

    def _collect_weather(self):
        if self.weather is None:
            raise ValueError("先にpresetを開いてください。")
        self._commit_transition(show_status=False)
        entered = {
            key: checked_number(key, variable.get())
            for key, variable in self.initial_vars.items()
        }
        self.weather = apply_initial_form(
            self.documents.weather,
            self.weather,
            self.environment.get(),
            entered,
        )
        return copy.deepcopy(self.weather)

    def validate(self):
        if self.documents is None:
            messagebox.showinfo("presetを開く", "先にE8.1 preset v1を開いてください。", parent=self.root)
            return
        try:
            weather = self._collect_weather()
            temp = self.validation_previews.begin()
            preset_path, _ = save_bundle(self.documents.preset, weather, temp, "validation")
            result = validate_with_viewers(preset_path, output_dir=temp / "captures")
            self.validation_previews.retain(result["paths"])
            self.validated_fingerprint = document_fingerprint(weather)
            self.save_button.state(["!disabled"])
            self.preview_3d_button.state(["!disabled"])
            self.preview_hybrid_button.state(["!disabled"])
            self.status.set(f"検証成功: 3D / HD-2D が各1280×720で読込・撮影しました（時刻 {2.0:g} 秒）。")
            messagebox.showinfo("検証成功", "3D quarter viewer と HD-2D P5 Field の実ローダーで読込・撮影しました。\n出力: 各 1280×720 PNG\n画像はエディタを閉じるまで「3D画像を開く」「HD-2D画像を開く」から開けます。", parent=self.root)
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            self.validation_previews.close()
            self.validated_fingerprint = None
            self.save_button.state(["disabled"])
            self.preview_3d_button.state(["disabled"])
            self.preview_hybrid_button.state(["disabled"])
            self.status.set("検証に失敗しました。設定を直してから再実行してください。")
            messagebox.showerror("検証に失敗しました", str(exc), parent=self.root)

    def open_preview(self, name: str):
        try:
            self.validation_previews.open(name)
        except (OSError, ValueError) as exc:
            messagebox.showerror("画像を開けません", str(exc), parent=self.root)

    def close(self):
        self.validation_previews.close()
        self.root.destroy()

    def save(self):
        if self.documents is None:
            return
        try:
            weather = self._collect_weather()
            if self.validated_fingerprint != document_fingerprint(weather):
                messagebox.showwarning("再検証が必要です", "最後の検証から設定が変わりました。保存前に3D / HD-2Dで再検証してください。", parent=self.root)
                self.save_button.state(["disabled"])
                return
            suggested = self.documents.preset_path.name.removesuffix(".envpreset.json") + "_edited.envpreset.json"
            selected = filedialog.asksaveasfilename(
                title="新しいpresetとして保存",
                initialdir=str(Path("outputs/envfx/e8/e8_3").resolve()),
                initialfile=suggested,
                defaultextension=".envpreset.json",
                filetypes=(("環境 preset", "*.envpreset.json"),),
            )
            if not selected:
                return
            target = Path(selected)
            suffix = ".envpreset.json"
            if not target.name.endswith(suffix):
                raise ValueError("ファイル名は .envpreset.json で終わる必要があります。")
            base_name = target.name[: -len(suffix)]
            saved_preset, saved_weather = save_bundle(
                self.documents.preset, weather, target.parent, base_name
            )
            self.status.set(f"新規保存しました: {saved_preset.name} と {saved_weather.name}")
            messagebox.showinfo("保存しました", f"新しい設定を保存しました。\n{saved_preset}\n{saved_weather}\n\n入力ファイルは変更していません。", parent=self.root)
        except (OSError, ValueError, FileExistsError) as exc:
            messagebox.showerror("保存できません", str(exc), parent=self.root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("preset", nargs="?", help="起動時に開く *.envpreset.json")
    args = parser.parse_args(argv)
    root = tk.Tk()
    EnvironmentEditor(root, args.preset)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
