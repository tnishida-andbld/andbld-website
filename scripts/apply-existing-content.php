<?php
/** Apply a checked text update batch to the development WordPress only. */

global $wpdb;

if (DB_NAME !== 'andbld_i0006s1'
    || untrailingslashit(get_option('home')) !== 'https://dev-20260601.andbld.co.jp'
    || untrailingslashit(get_option('siteurl')) !== 'https://dev-20260601.andbld.co.jp'
    || (string) get_option('blog_public') !== '0') {
    WP_CLI::error('Development environment check failed.');
}

$self_test = ($args[0] ?? '') === 'self-test';
$updates = $self_test ? [] : json_decode(file_get_contents($args[0]), true, 512, JSON_THROW_ON_ERROR);
if ((!$self_test && (!is_array($updates) || !$updates)) || !current_user_can('edit_posts')) {
    WP_CLI::error('Missing update batch or edit permission.');
}

$engines = $wpdb->get_col($wpdb->prepare(
    'SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN (%s, %s)',
    $wpdb->posts,
    $wpdb->postmeta
));
if (count($engines) !== 2 || array_unique($engines) !== ['InnoDB']) {
    WP_CLI::error('Development posts and post meta must be transactional.');
}

$read_post = static function ($id) use ($wpdb) {
    return $wpdb->get_row($wpdb->prepare(
        "SELECT ID, post_name, post_type, post_status, post_parent, post_author, post_date,
                post_title, post_content, post_excerpt FROM {$wpdb->posts} WHERE ID = %d FOR UPDATE",
        $id
    ), ARRAY_A);
};

$post_fields = ['post_title', 'post_content', 'post_excerpt'];
$touched = [];
$fixture_id = 0;
if (false === $wpdb->query('START TRANSACTION')) {
    WP_CLI::error('Failed to start development transaction.');
}

try {
    if ($self_test) {
        if (!post_type_exists('blog')) {
            throw new RuntimeException('Development blog post type is unavailable.');
        }
        $fixture_slug = 'andbld-sync-self-test-' . bin2hex(random_bytes(8));
        $before_fields = ['同期テスト', '<p>変更前</p>', '要約'];
        $date = current_time('mysql');
        $gmt = current_time('mysql', true);
        $inserted = $wpdb->insert($wpdb->posts, array_combine($post_fields, $before_fields) + [
            'post_type' => 'blog', 'post_status' => 'publish', 'post_name' => $fixture_slug,
            'post_author' => get_current_user_id(), 'post_date' => $date, 'post_date_gmt' => $gmt,
            'post_modified' => $date, 'post_modified_gmt' => $gmt, 'comment_status' => 'closed',
            'ping_status' => 'closed', 'to_ping' => '', 'pinged' => '', 'post_content_filtered' => '',
        ]);
        if ($inserted !== 1) {
            throw new RuntimeException('Could not create the development test fixture.');
        }
        $fixture_id = (int) $wpdb->insert_id;
        $updates = [[
            'id' => $fixture_id, 'type' => 'blog', 'slug' => $fixture_slug, 'thumb' => 0,
            'before' => $before_fields, 'after' => ['同期テスト更新', "<p>変更後 '例' \\ sample</p>", '要約更新'],
        ]];
    }
    foreach ($updates as $update) {
        $id = $update['id'];
        if (!is_int($id) || $id < 1 || isset($touched[$id])
            || !post_type_exists($update['type']) || !current_user_can('edit_post', $id)) {
            throw new RuntimeException('Unexpected update target.');
        }
        $before = $read_post($id);
        if (!$before || $before['post_name'] !== $update['slug'] || $before['post_type'] !== $update['type']
            || $before['post_status'] !== 'publish' || (int) $before['post_parent'] !== 0
            || array_values(array_intersect_key($before, array_flip($post_fields))) !== $update['before']) {
            throw new RuntimeException('Development article changed after planning.');
        }

        $meta = $wpdb->get_results($wpdb->prepare(
            "SELECT meta_key, meta_value FROM {$wpdb->postmeta}
             WHERE post_id = %d AND meta_key IN ('_edit_lock', '_thumbnail_id') FOR UPDATE",
            $id
        ), ARRAY_A);
        if ($wpdb->last_error) {
            throw new RuntimeException('Development post metadata lookup failed.');
        }
        $thumbnail = 0;
        foreach ($meta as $entry) {
            if ($entry['meta_key'] === '_edit_lock' && (int) $entry['meta_value'] >= time() - 150) {
                throw new RuntimeException('Development article is being edited.');
            }
            if ($entry['meta_key'] === '_thumbnail_id') {
                $thumbnail = max($thumbnail, (int) $entry['meta_value']);
            }
        }
        if ($thumbnail !== $update['thumb']) {
            throw new RuntimeException('Development featured image changed after planning.');
        }

        $changes = array_combine($post_fields, $update['after']);
        $touched[$id] = true;
        clean_post_cache($id);
        $result = wp_update_post(wp_slash(['ID' => $id] + $changes), true);
        if (is_wp_error($result) || (int) $result !== $id || $read_post($id) !== array_replace($before, $changes)) {
            throw new RuntimeException('WordPress did not store the expected article.');
        }
    }
    if (false === $wpdb->query($self_test ? 'ROLLBACK' : 'COMMIT')) {
        throw new RuntimeException('Development transaction could not be finalized.');
    }
} catch (Throwable $error) {
    $wpdb->query('ROLLBACK');
    foreach (array_keys($touched) as $id) {
        clean_post_cache($id);
    }
    WP_CLI::error($self_test ? 'Development self-test stopped: ' . $error->getMessage()
        : 'Development update stopped. Check the batch for a concurrent edit or verification failure.');
}

foreach (array_keys($touched) as $id) {
    clean_post_cache($id);
}
if ($self_test) {
    $remaining = $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*) FROM {$wpdb->posts} WHERE ID = %d OR post_parent = %d",
        $fixture_id,
        $fixture_id
    ));
    if ((string) $remaining !== '0') {
        WP_CLI::error('Could not verify test fixture rollback: ' . $fixture_id);
    }
    WP_CLI::line('SELF_TEST updated=1 rollback_verified=yes');
    return;
}
WP_CLI::success('Development articles updated and verified: ' . count($touched));
