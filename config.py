import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')

class Config:
    DIRECT_DASHBOARD = True
    SECRET_KEY = os.environ.get('SECRET_KEY', 'development-only-change-me')
    ORACLE_USER = os.environ.get('ORACLE_USER')
    ORACLE_PASSWORD = os.environ.get('ORACLE_PASSWORD')
    ORACLE_DSN = os.environ.get('ORACLE_DSN')
    INVOICE_DIR = BASE_DIR / 'invoices'
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
