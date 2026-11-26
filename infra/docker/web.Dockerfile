# React dev server image (development only). Build context: repository root.
FROM node:22-alpine

WORKDIR /app

COPY apps/web/package.json apps/web/package-lock.json* /app/
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

COPY apps/web /app

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
