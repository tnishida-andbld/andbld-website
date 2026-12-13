#!/usr/bin/env bash
# XServer production-to-development published-content sync.
set -euo pipefail
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin
export TZ=Asia/Tokyo

mode=${1:-plan}
case "$mode" in
    plan|apply|plan-updates|apply-updates) ;;
    *) exit 2 ;;
esac
prod=/home/andbld/andbld.co.jp/public_html
dev="$prod/dev-20260601.andbld.co.jp"
runner=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
state="$HOME/.andbld-content-sync"
[[ "$(id -un)" == andbld && ! -L "$state" && ! -L "$dev" ]]
mkdir -p -m 700 "$state"
[[ "$(realpath "$state")" == "$state" ]]
exec 9>"$state/lock"
flock -n 9 || { echo 'SKIP: another sync is running'; exit 0; }

job=$(mktemp -d "$state/run.XXXXXXXX")
echo "RUN ${job##*/} mode=$mode started=$(date -Is)"
on_exit() {
    local code=$?
    if (( code != 0 )); then echo "STOP code=$code details=${job##*/}"; fi
}
trap on_exit EXIT
wp83() {
    /usr/bin/php8.3 -d error_reporting=24575 /usr/bin/wp "$@"
}
config() {
    wp83 --path="$1" --skip-plugins --skip-themes config get "$2" --type="$3"
}
query() {
    wp83 --path="$1" --skip-plugins --skip-themes db query "$2" --batch --raw --skip-column-names
}
restricted_query() {
    query "$1" "START TRANSACTION READ ONLY; $2; ROLLBACK"
}
pp=$(config "$prod" table_prefix variable)
dp=$(config "$dev" table_prefix variable)
pdb=$(config "$prod" DB_NAME constant)
ddb=$(config "$dev" DB_NAME constant)
[[ -n "$pdb" && "$pdb" != "$ddb" && "$ddb" == andbld_i0006s1 ]]
[[ "$pp" =~ ^[a-zA-Z0-9_]+$ && "$dp" =~ ^[a-zA-Z0-9_]+$ ]]
purl=$(restricted_query "$prod" "SELECT TRIM(TRAILING '/' FROM option_value) FROM ${pp}options WHERE option_name IN ('home','siteurl') ORDER BY option_name")
durl=$(restricted_query "$dev" "SELECT TRIM(TRAILING '/' FROM option_value) FROM ${dp}options WHERE option_name IN ('home','siteurl','blog_public') ORDER BY option_name")
[[ "$purl" == $'https://andbld.co.jp\nhttps://andbld.co.jp' ]]
[[ "$durl" == $'0\nhttps://dev-20260601.andbld.co.jp\nhttps://dev-20260601.andbld.co.jp' ]]

inventory() {
    local root=$1 prefix=$2 raw_fields=
    if [[ "${3:-}" == raw ]]; then
        raw_fields="'title',p.post_title, 'body',p.post_content, 'excerpt',p.post_excerpt,"
    fi
    restricted_query "$root" "SELECT JSON_OBJECT(
        'id',p.ID, 'type',p.post_type, 'slug',p.post_name, 'status',p.post_status,
        'parent',p.post_parent, $raw_fields
        'thumb', COALESCE((SELECT MAX(CAST(m.meta_value AS UNSIGNED)) FROM ${prefix}postmeta m
                            WHERE m.post_id=p.ID AND m.meta_key='_thumbnail_id'),0),
        'thumbpath', COALESCE((SELECT MAX(a.meta_value) FROM ${prefix}postmeta m
            JOIN ${prefix}postmeta a ON a.post_id=CAST(m.meta_value AS UNSIGNED)
                  AND a.meta_key='_wp_attached_file'
            WHERE m.post_id=p.ID AND m.meta_key='_thumbnail_id'),''),
        'signature',SHA2(CONCAT_WS(CHAR(31),p.post_title,p.post_date),256),
        'content',SHA2(CONCAT_WS(CHAR(31),p.post_title,
            REPLACE(p.post_content,'dev-20260601.andbld.co.jp','andbld.co.jp'),
            REPLACE(p.post_excerpt,'dev-20260601.andbld.co.jp','andbld.co.jp')),256))
        FROM ${prefix}posts p WHERE p.post_type IN ('blog','post','page')
          AND p.post_name<>'' AND p.post_status IN ('publish','draft','private','pending','future','trash')
        ORDER BY p.ID"
}

if [[ "$mode" == plan-updates || "$mode" == apply-updates ]]; then
    baseline="$state/existing-content-baseline.json"
    update_planner="$runner/plan-content-sync.py"
    review="$state/existing-update-review-required"
    [[ -s "$baseline" && ! -L "$baseline" ]]
    inventory "$prod" "$pp" raw > "$job/production.jsonl"
    inventory "$dev" "$dp" raw > "$job/before.jsonl"
    python3 "$update_planner" --prepare-updates "$job/updates.json" \
        "$baseline" "$job/production.jsonl" "$job/before.jsonl"
    [[ "$mode" == apply-updates ]] || exit 0
    [[ ! -e "$review" && ! -e "$state/review-required" ]]
    if [[ "$(head -c 2 "$job/updates.json")" == '[]' ]]; then
        echo 'UPDATE_SUMMARY updated=0'
        exit 0
    fi
    /usr/bin/php8.3 -l "$runner/apply-existing-content.php"
    user_id=$(wp83 --path="$dev" --skip-plugins --skip-themes user list --role=administrator --field=ID |
        awk '/^[0-9]+$/ && !seen { print; seen=1 }')
    [[ "$user_id" =~ ^[1-9][0-9]*$ ]]
    wp83 --path="$dev" --skip-plugins --skip-themes db export "$job/development-before.sql" > "$job/backup.log" 2>&1
    [[ -s "$job/development-before.sql" ]]
    inventory "$prod" "$pp" raw > "$job/production-recheck.jsonl"
    cmp -s "$job/production.jsonl" "$job/production-recheck.jsonl"
    inventory "$dev" "$dp" raw > "$job/development-recheck.jsonl"
    cmp -s "$job/before.jsonl" "$job/development-recheck.jsonl"
    echo "${job##*/}" > "$review"
    wp83 --path="$dev" --skip-plugins --user="$user_id" \
        eval-file "$runner/apply-existing-content.php" "$job/updates.json" > "$job/update.log" 2>&1
    inventory "$dev" "$dp" raw > "$job/after.jsonl"
    python3 "$update_planner" --advance-baseline "$job/updates.json" \
        "$baseline" "$job/production.jsonl" "$job/after.jsonl"
    rm -- "$review"
    exit 0
fi

inventory "$prod" "$pp" > "$job/production.jsonl"
inventory "$dev" "$dp" > "$job/before.jsonl"
planner="$runner/sync-content-batch.py"
python3 "$planner" plan "$job/production.jsonl" "$job/before.jsonl" "$job/plan.json"
[[ "$mode" == apply ]] || exit 0
[[ ! -e "$state/review-required" ]] || { echo 'STOP: previous import requires review'; exit 1; }
ids=$(python3 "$planner" ids "$job/plan.json")
[[ -n "$ids" ]] || { echo 'SUMMARY added=0'; exit 0; }
[[ "$ids" =~ ^[1-9][0-9]*(,[1-9][0-9]*)*$ ]]
[[ -r "$dev/wp-content/plugins/wordpress-importer/wordpress-importer.php" ]]

# Export selected IDs only. Full WXR is never stored in the web directory.
wp83 --path="$prod" --skip-plugins --skip-themes export --post__in="$ids"     --with_attachments --skip_comments --stdout > "$job/raw.xml" 2>"$job/export.log"
python3 "$planner" sanitize "$job/raw.xml" "$job/import.xml" "$job/plan.json"
rm -f -- "$job/raw.xml"

# Choose the same existing author strategy used during the initial import.
user_id=$(wp83 --path="$dev" --skip-plugins --skip-themes user list --role=administrator --field=ID |
    awk '/^[0-9]+$/ && !seen { print; seen=1 }')
[[ "$user_id" =~ ^[1-9][0-9]*$ ]]
skip=$(wp83 --path="$dev" --skip-plugins --skip-themes option get active_plugins --format=json |
    python3 -c 'import json,re,sys
names=[re.sub(r"[.]php\Z", "", s.split("/", 1)[0]) for s in json.load(sys.stdin)]
assert all(re.fullmatch(r"[A-Za-z0-9_-]+",n) for n in names)
print(",".join(n for n in names if n != "wordpress-importer"))')
settings=()
[[ -z "$skip" ]] || settings+=("--skip-plugins=$skip")

wp83 --path="$dev" --skip-plugins --skip-themes db export "$job/development-before.sql" > "$job/backup.log" 2>&1
[[ -s "$job/development-before.sql" ]]
inventory "$dev" "$dp" > "$job/recheck.jsonl"
cmp -s "$job/before.jsonl" "$job/recheck.jsonl"

activated=0
cleanup() {
    local code=$?
    if (( activated )); then
        if ! wp83 --path="$dev" --skip-plugins --skip-themes plugin deactivate wordpress-importer             >>"$job/import.log" 2>&1; then
            echo 'STOP: could not restore importer state'
            exit 1
        fi
    fi
    if (( code != 0 )); then echo "STOP code=$code details=${job##*/}"; fi
}
trap cleanup EXIT
echo "${job##*/}" > "$state/review-required"
if ! wp83 --path="$dev" --skip-plugins --skip-themes plugin is-active wordpress-importer; then
    wp83 --path="$dev" --skip-plugins --skip-themes plugin activate wordpress-importer >"$job/import.log" 2>&1
    activated=1
fi
wp83 --path="$dev" "${settings[@]}" --user="$user_id" import "$job/import.xml" --authors=skip >>"$job/import.log" 2>&1
if grep -Eiq 'failed to import|^error:|fatal error' "$job/import.log"; then
    echo 'STOP: import log contains errors'
    exit 1
fi
inventory "$dev" "$dp" > "$job/after.jsonl"
python3 "$planner" verify "$job/before.jsonl" "$job/after.jsonl" "$job/plan.json" "$dev/wp-content/uploads"
if (( activated )); then
    wp83 --path="$dev" --skip-plugins --skip-themes plugin deactivate wordpress-importer >>"$job/import.log" 2>&1
    activated=0
fi
rm -- "$state/review-required"
