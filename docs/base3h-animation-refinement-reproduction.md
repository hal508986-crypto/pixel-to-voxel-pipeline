# 3頭身素体モーションの研究再現と現行生成

研究アーカイブの`rebuild.py`は当時の実装・結果を再現するため、基準revisionを固定している。現行mainのビルダーへ差し替えない。

## 研究候補の再現

基準revision `eab9e9cc9df8edaa4b277f1c323c614c3ce80b0f` の別worktreeを用意し、そのリポジトリを明示して実行する。

```powershell
git worktree add --detach ..\pixel-to-voxel-pipeline-base3h-research eab9e9cc9df8edaa4b277f1c323c614c3ce80b0f
$py = '.\.venv\Scripts\python.exe'
$repo = '..\pixel-to-voxel-pipeline-base3h-research'
& $py docs\research\base3h-animation-refinement\rebuild.py --repo-root $repo --check-only
& $py docs\research\base3h-animation-refinement\rebuild.py --repo-root $repo --out-dir outputs\base3h_research_rebuild --audit
```

`rebuild.py`の所在は現行作業ツリー側、`--repo-root`は固定revisionのworktreeを指す。研究成果・manifest・記録済み監査の書換えは禁止。作業後は必要に応じて`git worktree remove ..\pixel-to-voxel-pipeline-base3h-research`でworktreeを片付ける。

## 現行の正式GLB生成

現行生成経路は`configs/voxel_base3h_ref_skeleton.json`と`configs/voxel_base3h_ref_animations.json`を使う。研究再現とは別の手順であり、検証時は正本を上書きしない出力先を指定する。

```powershell
& .\.venv\Scripts\python.exe scripts\build_voxel_base3h_ref.py --out-dir outputs\base3h_formal_check
```

