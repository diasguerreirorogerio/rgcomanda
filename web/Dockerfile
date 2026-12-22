FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Versão (commit) desta build, passada pelo scripts/atualizar.sh. Muda a cada
# atualização, então a tela é sempre construída de novo (nunca sai do cache
# de uma build antiga) e o version.json diz qual versão está no ar.
ARG VERSAO=dev
RUN VITE_VERSAO="$VERSAO" npm run build \
    && printf '{"versao":"%s"}\n' "$VERSAO" > dist/version.json

FROM nginx:1.27-alpine
ARG VERSAO=dev
LABEL org.opencontainers.image.revision="$VERSAO"
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY seguranca.conf /etc/nginx/seguranca.conf
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 80
