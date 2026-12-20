# GPT-6 Luna 移行の確認

[`gpt-4o` と `gpt-4o-mini` のAPI終了は2027年1月14日](https://developers.openai.com/api/docs/deprecations#upcoming-deprecations)。
テキスト・画像のPFC推定、投稿文、日次・週次コメントを `gpt-6-luna` へ移します。
Chat Completionsのまま `reasoning_effort="none"` を指定し、週次の採点は従来どおりPythonが行います。

## APIキーなしで検証

```sh
python -m pip install -e '.[dev]'
python -m pytest -q
```

新しい回帰テストはローカルのFastAPIとOpenAI SDKを使い、HTTP応答だけを置き換えます。
架空の日本語テキスト・JPEG、PFC JSON、投稿文、日次・週次JPEG、AI失敗時の画像生成を検証します。
実APIでの出力品質、モデル利用権限、応答速度はこのテストの対象外です。

## 実モデルで確認（任意、マージ前）

検証専用の `OPENAI_API_KEY` を環境変数に設定し、`OPENAI_MODEL=gpt-6-luna` で実行します。

```sh
python -m scripts.luna_smoke
```

架空の食事データでOpenAI APIを5回呼びます（API料金が発生します）。
Instagram、Railway、diet-mcpへの接続、記録保存、投稿は行いません。
表示された投稿文・講評が入力の品名や数値に沿い、存在しない食事・曜日・数値を
作っていないか確認します。PFCは推定値で、架空の画像の数値を正解とはみなしません。

## 本番反映は別作業

稼働中のRailwayデプロイと利用モデルを確認してから、意図的にマージします。
本番に `OPENAI_MODEL` が未設定なら既定は `gpt-6-luna` です。
設定済みの場合は旧モデルIDが残っていないか確認してください。
切替後は、投稿有無だけでなくコメントの有無と
`daily_advice_fallback` / `weekly_comment_fallback` のログも確認します。
