# 配車エンジン（試作）

## 概要
配送依頼データから、ドライバーと車両を自動割り当てして、依頼CSVを更新するPythonプログラムです。

## ファイル構成
- `dispatch_engine.py`: 配車ロジック本体
- `google_routes.py`: Google Routes API連携
- `request_excel.csv`: 依頼データ（更新対象）
- `driver_master.csv`: ドライバーマスタ
- `vehicle_master.csv`: 車両マスタ
- `resource_calendar.csv`: 稼働不可予定
- `work_time_definition.csv`: 作業時間定義（付帯作業など）
- `requirements.txt`: 必要ライブラリ一覧

## 必要環境
- Python 3.10以上（推奨）
- pip

## セットアップ
1. 仮想環境を有効化
2. 依存関係をインストール

```bash
pip install -r requirements.txt
```

## 実行方法
- 通常実行

```bash
python dispatch_engine.py
```

- 自社配車計画済みだけ再配車

```bash
python dispatch_engine.py --planned-only
```

## Google Routes APIを使う場合
`google_routes.py` は `GOOGLE_MAPS_API_KEY` を参照します。

- プロジェクト直下の `.env` に設定する
- もしくは環境変数として設定する

例（.env）:

```env
GOOGLE_MAPS_API_KEY=your_api_key_here
```

## 入出力
- 入力: 各種CSVマスタと依頼CSV
- 出力: `request_excel.csv` を上書き更新
- 配車できない依頼は、ターミナルに理由を表示

## データについて
- このリポジトリに含まれるCSVは、動作確認と説明用のダミーデータです
- 実在する個人・企業・住所・案件情報とは関係ありません
- 実運用時は、実データに置き換えて利用してください

## 注意
- 実運用前に元データのバックアップを取ってください
- `request_excel.csv` は上書きされます
