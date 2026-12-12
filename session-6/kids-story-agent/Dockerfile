# Kids story agent: opencode (the agent runtime) + a small Python app that validates and renders the result.
FROM node:22-alpine
ARG OPENCODE_VERSION=1.18.32

# python3 for the app (standard library only), git + ripgrep because opencode expects them.
RUN apk add --no-cache python3 git ripgrep \
 && npm install -g opencode-ai@${OPENCODE_VERSION} \
 && npm cache clean --force \
 && mkdir -p /out /tmp/home && chmod 1777 /out /tmp/home

WORKDIR /app
COPY app/ /app/app/
COPY opencode/ /app/opencode/

# Locked-down opencode: no updates, sharing, model-list or LSP downloads, no reading ~/.claude, and no project config,
# so nothing the agent writes can change its own permissions. It may only use the `write` tool, inside its job folder.
ENV PYTHONPATH=/app/app \
    PYTHONUNBUFFERED=1 \
    OPENCODE_CONFIG=/app/opencode/opencode.json \
    OPENCODE_DISABLE_AUTOUPDATE=1 \
    OPENCODE_DISABLE_SHARE=1 \
    OPENCODE_DISABLE_LSP_DOWNLOAD=1 \
    OPENCODE_DISABLE_CLAUDE_CODE=1 \
    OPENCODE_DISABLE_PROJECT_CONFIG=1 \
    OPENCODE_DISABLE_MODELS_FETCH=1 \
    HOME=/tmp/home \
    STORY_OUT_DIR=/out \
    STORY_MODEL=anthropic/claude-sonnet-4.5 \
    OPENROUTER_BASE_URL=https://openrouter.ai/api/v1

# Not root. (Pass --user "$(id -u):$(id -g)" so files written to a mounted /out belong to you.)
USER node
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD python3 -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status == 200 else 1)" || exit 1

# `docker run ... kids-story "a shy dragon"`  -> writes /out/<title>-1.html and exits
# `docker run -p 8080:8080 ... kids-story serve` -> web form on port 8080
ENTRYPOINT ["python3", "-m", "story_agent"]
CMD ["--help"]
