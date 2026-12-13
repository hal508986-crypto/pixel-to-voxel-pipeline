"""R11 Quality-Diversity 探索基盤（生成器・特徴量・評価器・探索・Archive を疎結合に分離）。

コア（interfaces / archive / algorithms / metrics）は numpy のみ。特徴量抽出のみ scipy.ndimage を使う。
R01（Voxel IR）・R06（品質ゲート）は任意接続で、未導入でも単独動作する。
"""
