# Сайт программы на корне домена (SERVER_PLATFORM_SITE=1): главная, страницы
# функций, цены, регистрация. Подключается из блоков, которые пишет
# tire-domains (deploy/domains.sh). В отличие от lk.inc — сайт видят
# поисковики, а «/» ведёт на главную, а не на страницу записи.

add_header X-Content-Type-Options "nosniff" always;
add_header X-Frame-Options "SAMEORIGIN" always;
add_header Referrer-Policy "strict-origin-when-cross-origin" always;

client_max_body_size 1m;
proxy_read_timeout 60s;
proxy_connect_timeout 10s;

location ^~ /.well-known/acme-challenge/ {
    root /var/www/tire-acme;
}

# Регистрация: письма с кодом и заведение организаций
location /signup/ {
    limit_req zone=tire_codes burst=5 nodelay;
    proxy_pass http://127.0.0.1:8000;
    include /etc/nginx/proxy_params;
}

location = /signup {
    limit_req zone=tire_codes burst=5 nodelay;
    proxy_pass http://127.0.0.1:8000;
    include /etc/nginx/proxy_params;
}

# Стиль, скрипт, снимки экранов
location /s/ {
    limit_req zone=tire_common burst=80 nodelay;
    proxy_pass http://127.0.0.1:8000;
    include /etc/nginx/proxy_params;
}

# Дашборд и служебное — не на сайте
location = /d { return 404; }
location /staff/ { return 404; }
location /dashboard/ { return 404; }
location /platform/ { return 404; }
location /docs { return 404; }
location /redoc { return 404; }
location /openapi.json { return 404; }

location / {
    limit_req zone=tire_common burst=40 nodelay;
    proxy_pass http://127.0.0.1:8000;
    include /etc/nginx/proxy_params;
}

access_log /var/log/nginx/tire-site-access.log;
error_log /var/log/nginx/tire-site-error.log;
