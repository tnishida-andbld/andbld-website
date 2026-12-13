<?php
/** Apply a checked text update batch to the development WordPress only. */

global $wpdb;

if (DB_NAME !== 'andbld_i0006s1'
    || untrailingslashit(get_option('home')) !== 'https://dev-20260601.andbld.co.jp'
    || untrailingslashit(get_option('siteurl')) !== 'https://dev-20260601.andbld.co.jp'
    || (string) get_option('blog_public') !== '0') {
    WP_CLI::error('Development environment check failed.');
}

$updates = json_decode(file_get_contents($args[0]), true, 512, JSON_THROW_ON_ERROR);
if (!is_array($updates) || !$updates || !current_user_can('edit_posts')) {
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
if (false === $wpdb->query('START TRANSACTION')) {
    WP_CLI::error('Failed to start development transaction.');
}

try {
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
    if (false === $wpdb->query('COMMIT')) {
        throw new RuntimeException('Development transaction could not be committed.');
    }
} catch (Throwable $error) {
    $wpdb->query('ROLLBACK');
    foreach (array_keys($touched) as $id) {
        clean_post_cache($id);
    }
    WP_CLI::error('Development update stopped. Check the batch for a concurrent edit or verification failure.');
}

foreach (array_keys($touched) as $id) {
    clean_post_cache($id);
}
WP_CLI::success('Development articles updated and verified: ' . count($touched));
