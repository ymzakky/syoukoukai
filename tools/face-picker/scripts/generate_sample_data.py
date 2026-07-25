"""動作確認用のサンプルデータを生成する。

store-sorter で振り分けた後の状態、つまり
``sample_data/<事業者名>/<画像>`` という構成を作る。

各フォルダの内訳は意図的にばらしてある:
  - きれいな証明写真が 1 枚（自動確定を期待）
  - 顔が小さい／端に寄っている／背景が雑多（未解決になりやすい）
  - 顔写真が 2 枚（複数候補 → 最有力を自動採用）
  - 顔なし（手動でも選べないケースの表示確認）

使い方:
    .venv\\Scripts\\python.exe scripts/generate_sample_data.py [--out sample_data]
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import synthetic  # noqa: E402

# 架空の事業者名
BUSINESS_NAMES: List[str] = [
    "からあげ専門店コッコ",
    "けんちん汁の会",
    "とうもろこし天ぷら",
    "クレープ屋ふわり",
    "りんご飴専門店",
    "やきとり鳥辰",
    "たこ焼き山田",
    "焼きそば大黒屋",
    "かき氷しろくま",
    "わたあめ工房",
    "串カツ田中商店",
    "ホットドッグ星",
    "ベビーカステラ本舗",
    "チョコバナナ屋",
    "焼きとうもろこし丸",
    "五平餅の郷",
    "みたらし団子処",
    "レモネードスタンド",
    "ケバブハウス八王子",
    "たい焼き ひらき",
]


def _save(img, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=92)


def generate(out_dir: Path, seed: int = 42) -> None:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    for i, name in enumerate(BUSINESS_NAMES):
        folder = out_dir / name
        # 種別を決める: 0-11 通常 / 12-15 難あり / 16-17 顔2枚 / 18-19 顔なし
        if i < 12:
            kind = "normal"
        elif i < 16:
            kind = "hard"
        elif i < 18:
            kind = "two_faces"
        else:
            kind = "no_face"

        n_food = rng.randint(2, 4)
        slots: List[str] = ["food"] * n_food

        if kind == "normal":
            slots.append("face")
        elif kind == "hard":
            slots.append(rng.choice(["small_face", "offset_face", "busy_face"]))
        elif kind == "two_faces":
            slots.extend(["face", "face2"])

        rng.shuffle(slots)

        for idx, slot in enumerate(slots, start=1):
            ext = ".png" if idx == 4 else ".jpg"
            filename = f"{name}_{idx:02d}{ext}"
            if slot == "food":
                img = synthetic.make_food_image(seed=rng.randint(0, 9999))
            elif slot == "face":
                img = synthetic.make_face_image(face_scale=1.25, seed=i)
            elif slot == "face2":
                img = synthetic.make_face_image(face_scale=1.15, seed=i + 500)
            elif slot == "small_face":
                img = synthetic.make_face_image(face_scale=0.55, seed=i)
            elif slot == "offset_face":
                img = synthetic.make_face_image(
                    face_scale=1.1, center=(0.25, 0.35), seed=i
                )
            else:  # busy_face
                img = synthetic.make_face_image(
                    face_scale=1.2, bg_noise=45.0, seed=i
                )
            _save(img, folder / filename)

    print(f"サンプルデータを生成しました: {out_dir}")
    print(f"  事業者フォルダ: {len(BUSINESS_NAMES)} 件")


def main() -> None:
    parser = argparse.ArgumentParser(description="サンプルデータを生成する")
    parser.add_argument(
        "--out",
        default="sample_data",
        help="出力先フォルダ（既定: sample_data）",
    )
    parser.add_argument("--seed", type=int, default=42, help="乱数シード")
    args = parser.parse_args()

    base = Path(__file__).resolve().parent.parent
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = base / out_dir
    generate(out_dir, seed=args.seed)


if __name__ == "__main__":
    main()
