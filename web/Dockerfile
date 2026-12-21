FROM nginx:1.27-alpine
COPY mark.svg index.html styles.css app.js i18n.js globe-analytics.js countries.json globe-lab.js earth-lab.jpg /usr/share/nginx/html/
RUN echo 'add_header Cache-Control "no-cache";' > /etc/nginx/conf.d/cache.conf
EXPOSE 80
COPY hangar.js /usr/share/nginx/html/
