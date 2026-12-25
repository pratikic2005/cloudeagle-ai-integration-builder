FROM python:3.12-slim

# Standard library only: there is nothing to pip install.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOST=0.0.0.0 PORT=8765
WORKDIR /srv/app
COPY . .

RUN useradd --create-home --uid 1001 builder \
    && mkdir -p generations runs \
    && chown -R builder:builder generations runs
USER builder

EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ['PORT'], timeout=4)"

# Keys come from the host's environment settings (GEMINI_API_KEY, GEMINI_FREE_TIER_CONFIRMED, OPENROUTER_API_KEY, APP_PASSWORD), never from the image.
CMD ["python", "-m", "app.server"]
