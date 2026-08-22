FROM nginx:1.27-alpine

RUN rm -f /etc/nginx/conf.d/default.conf \
    && mkdir -p /var/cache/nginx/api \
    && chown -R nginx:nginx /var/cache/nginx

COPY nginx/nginx.conf /etc/nginx/conf.d/survey.conf
COPY nginx/proxy_params /etc/nginx/proxy_params
COPY frontend/ /usr/share/nginx/html/
