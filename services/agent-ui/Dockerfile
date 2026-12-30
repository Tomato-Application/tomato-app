FROM nginxinc/nginx-unprivileged:1.29.4-alpine

COPY --chown=nginx:nginx index.html /usr/share/nginx/html/index.html
COPY --chown=nginx:nginx styles.css /usr/share/nginx/html/styles.css
COPY --chown=nginx:nginx app.js /usr/share/nginx/html/app.js
COPY --chown=nginx:nginx nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
