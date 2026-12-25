from .envfile import load_dotenv

load_dotenv()  # make `.env` available to every entry point (server, evals, provider check) before settings are read
