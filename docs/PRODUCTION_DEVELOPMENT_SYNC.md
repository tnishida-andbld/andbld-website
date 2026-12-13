# ProductionからDevelopmentへの記事同期

2026年12月13日、初回同期と以降の定期実行を西田が依頼。毎回の承認は不要。
Kiro原稿は同期後にDevelopmentで確認する。Productionへの公開は別の操作。

## 初回

- D-0016の環境識別と切り戻し手順を再利用する。Productionは読み取り元、Developmentは書き込み先。
- Productionの公開記事、固定ページ、参照する公開画像を取得する。Developmentの編集途中の記事を抽出し、既存の本文と画像を退避する。
- 対象環境はURLとDBで照合する。DevelopmentのURL、認証、検索非公開、メール・cron停止、ユーザーと外部連携設定を保持する。テーマはGitHub mainを基準とする。
- 旧環境を残した状態で代表ページ、Kiro比較記事、画像と目次を照合する。成功した記事だけの基準値を保存する。

## 定期実行

毎日1回を初期案とする。記事の安定キーは投稿タイプと公開パス。
参照画像と環境固有のURLを正規化した同じ表現からSHA-256を算出する。

    python3 scripts/plan-content-sync.py baseline.json production.json development.json

入力は安定キーとSHA-256のJSONオブジェクト。例では内部キーの型は blog、パスは /blogs/example/。
基準ファイルには前回照合済みの値を保存する。初回に既存のDevelopment値を基準として機械的に採用しない。
同期前に対象キーの現値を再照合し、addとupdateのみ自動反映する。同じキーにDevelopmentの編集がある場合、または本番から消えた場合は保留する。
同時実行を避け、公開画像の存在と書き込み結果を検証する。失敗や競合を通知し、成功した対象だけ基準値を進める。

## 現在の接続

手元で検証できるのは差分判定。既存GitHub ActionsはDevelopmentテーマ配備または読み取り調査。
本番の公開コンテンツ取得とDevelopmentの記事更新に使える認証済み経路を確立してから、実際の同期先で初回と再実行を検証する。
