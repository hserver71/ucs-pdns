<?php
/**
 * Read backend.mem (append-only: client_id\tsub_domain per line), merge to JSON, POST, clear.
 * Run via cron: * * * * * /usr/bin/php /etc/pdns/pdns-send-newlines.php
 */

$memFile = '/var/log/pdns/backend.mem';
$apiUrl = 'http://172.110.220.100:8000/api/insertNewLines';

if (!is_file($memFile)) {
    exit(0);
}

$lines = file($memFile, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
$data = [];

foreach ($lines as $line) {
    if (strpos($line, "\t") !== false) {
        [$cid, $sub] = explode("\t", $line, 2);
        $data[$cid] = $data[$cid] ?? [];
        if (!in_array($sub, $data[$cid])) {
            $data[$cid][] = $sub;
        }
    }
}

if (empty($data)) {
    exit(0);
}

$json = json_encode($data);

$ch = curl_init($apiUrl);
curl_setopt_array($ch, [
    CURLOPT_POST => true,
    CURLOPT_POSTFIELDS => $json,
    CURLOPT_HTTPHEADER => ['Content-Type: application/json'],
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_TIMEOUT => 10,
]);

$response = curl_exec($ch);
$httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
curl_close($ch);

if ($httpCode >= 200 && $httpCode < 300) {
    file_put_contents($memFile, '');
}
