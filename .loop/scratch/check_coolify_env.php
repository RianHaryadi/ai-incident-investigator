<?php
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
$application = App\Models\Application::where('uuid', 'le6cfrccuclntkz5extplpqx')->firstOrFail();
$required = [
    'API_IMAGE', 'WEB_IMAGE', 'POSTGRES_DB', 'POSTGRES_USER',
    'POSTGRES_PASSWORD', 'DATABASE_URL', 'LLM_PROVIDER', 'LLM_MODEL',
    'LLM_API_KEY', 'INGEST_API_KEY', 'OPERATOR_API_KEY',
    'ALERT_TELEGRAM_BOT_TOKEN', 'ALERT_TELEGRAM_CHAT_ID',
    'DASHBOARD_BASIC_AUTH_USER', 'DASHBOARD_BASIC_AUTH_PASSWORD',
    'INVESTIGATOR_NETWORK_NAME',
];
$failed = false;
foreach ($required as $key) {
    $rows = $application->environment_variables()->where('key', $key)->where('is_preview', false)->get();
    $value = $rows->first()?->value ?? '';
    $ok = $rows->count() === 1 && $value !== '' && !str_starts_with($value, '__FILL_');
    if ($key === 'DATABASE_URL') {
        $ok = $ok && str_contains($value, '@db:5432/');
    }
    if ($key === 'OPERATOR_API_KEY') {
        $ok = $ok && strlen($value) >= 32 && preg_match('/^[A-Za-z0-9._~-]+$/', $value) === 1;
    }
    if ($key === 'DASHBOARD_BASIC_AUTH_USER') {
        $ok = $ok && preg_match('/^[A-Za-z0-9._~-]+$/', $value) === 1;
    }
    echo $key . '|' . ($ok ? 'ready' : 'invalid') . PHP_EOL;
    $failed = $failed || !$ok;
}
exit($failed ? 1 : 0);
