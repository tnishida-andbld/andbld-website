# ProductionからDevelopmentへの記事同期

2026年12月13日、初回同期と以降の定期実行を西田が依頼。毎回の承認は不要。
Kiro原稿はDevelopmentでプレビューし、西田の最終承認後に対象記事へ反映する。

## 初回

- D-0016の環境識別と切り戻し手順を再利用する。Productionは読み取り元、Developmentは書き込み先。
- Productionの公開記事、固定ページ、参照する公開画像を取得する。Developmentの編集途中の記事を抽出し、既存の本文と画像を退避する。
- 対象環境はURLとDBで照合する。DevelopmentのURL、認証、検索非公開、メール・cron停止、ユーザーと外部連携設定を保持する。テーマはGitHub mainを基準とする。
- 旧環境を残した状態で代表ページ、Kiro比較記事、画像と目次を照合する。成功した記事だけの基準値を保存する。

## 既存記事の更新判定

稼働版の照合キーは投稿タイプとスラッグ。基準値はタイトル・本文・抜粋のSHA-256で、本文と抜粋の開発ドメインを正規化して比較する。

    python3 scripts/plan-content-sync.py baseline.json production.json development.json

入力は安定キーとSHA-256のJSONオブジェクト。例では内部キーの型は blog、パスは /blogs/example/。
基準ファイルには前回照合済みの値を保存する。初回に既存のDevelopment値を基準として機械的に採用しない。
更新前に現値を再照合する。同じキーにDevelopmentの編集がある場合や本番から消えた場合は保留する。書き込み結果を確認できた更新だけ基準値を進める。

## 現在の接続

同期はエックスサーバー内のWP-CLIとCronで実行する。初回設定と手動確認は西田のWindows端末からSSHで行った。

## 2026年12月13日の初回実施結果

- エックスサーバーの別々のWordPress環境・DBを照合。共通112件はタイトル・本文・抜粋が一致し、追加候補31件と開発のみにある5件を確認した。
- 本番の `post:website-renewal` と開発の `post:hello-world` は、タイトル・公開日時・URLを正規化した本文が一致した。開発の既存URLを保持した。定期同期ではこの組を照合対象に含め、別記事として自動追加しない。照合時に内容が変わっていれば保留する。
- 開発DBの直前バックアップをサーバーの非公開領域に作成。残り30件を開発に取り込み、すべて公開状態で存在し、既存コンテンツの照合項目に変更0件、アイキャッチ参照先の欠損0件を確認した。
- 西田が開発環境の表示を確認し、問題なしと報告した。本番サイトへの書き込みは行っていない。

## 新規記事の定期実行

サーバーの公開ディレクトリ外に二つのスクリプトを置く。PHP 8.3、WP-CLI、Python 3.6.8で確認済み、flock、開発のWordPress Importerが必要。

    $HOME/.andbld-content-sync/bin/run-content-sync.sh plan
    $HOME/.andbld-content-sync/bin/run-content-sync.sh apply

最初は plan を実行し、前回の取り込み済み記事が追加候補に選ばれないことを確認する。
2026年12月13日に、毎日04:00 JSTのCronを登録した。手動実行は正常終了し、新規候補は0件だった。

    umask 077; /bin/bash /home/andbld/.andbld-content-sync/bin/run-content-sync.sh apply >> /home/andbld/.andbld-content-sync/cron.log 2>&1

初版の自動反映対象は公開済みの新規記事。既存記事の差分、開発側の別版、同名・同日、階層付き記事、既知の別URLは保留する。
本番の公開記事から候補と関連する画像を選び、開発DBのバックアップ取得後に取り込む。実行直前に開発の一覧を再照合する。
バッチ後は既存記事のスナップショット、新規記事の公開状態とアイキャッチの実ファイルを確認する。
不完全な取り込みは review-required を残し、その後のapplyを止める。公開ページでの表示、本文に直書きされた画像、すべてのメタデータの同一性は別途確認する。
Cron停止時はサーバーパネルで該当ジョブのみ停止する。レビュー記録やバックアップは公開領域に置かない。ログ通知とバックアップの保持期間は未設定。

## 既存記事の定期実行

2026年12月13日に、毎日04:20 JSTのCronを登録した。

    umask 077; /bin/bash /home/andbld/.andbld-content-sync/preview-340b68d/run-content-sync.sh apply-updates >> /home/andbld/.andbld-content-sync/cron.log 2>&1

照合の基準を `~/.andbld-content-sync/existing-content-baseline.json` に保存した。タイトル・本文・抜粋が一致した113件を収録し、本文差分がある29件は保留した。既存記事の更新は、本番だけで変更され、HTML・リンク・画像の参照を維持できるテキスト変更を対象とする。

手動実行では開発DB内でテスト記事1件を更新し、ロールバック後に記事と関連リビジョンが残っていないことを確認した。実記事は対象0件、保留29件だった。更新失敗により `existing-update-review-required` が残った場合は、該当実行のログと開発DBの状態を確認してから再開する。

初回の定期実行は2026年12月14日の予定。共通の `cron.log` に当日の `mode=apply` と `SUMMARY added=`、`mode=apply-updates` と `UPDATE_SUMMARY updated=` が出たことを確認する。初回の定期実行および実記事の初回更新は未確認。
