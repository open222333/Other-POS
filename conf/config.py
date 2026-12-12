import json
from datetime import timedelta
from src import FLASK_JSON_PATH, JWT_ACCESS_TOKEN_EXPIRES_HOURS, JWT_REFRESH_TOKEN_EXPIRES_DAYS

with open(FLASK_JSON_PATH, 'r') as f:
    conf = json.loads(f.read())


class BasicConfig(object):
    """基本設定

    [配置管理](https://dormousehole.readthedocs.io/en/latest/config.html)

    Args:
        object (_type_): _description_

    Returns:
        _type_: _description_
    """    """Base config, uses staging database server."""
    SECRET_KEY = conf['SECRET_KEY']
    JWT_SECRET_KEY = conf['SECRET_KEY']
    JWT_ACCESS_TOKEN_EXPIRES  = timedelta(hours=JWT_ACCESS_TOKEN_EXPIRES_HOURS)
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=JWT_REFRESH_TOKEN_EXPIRES_DAYS)
    JWT_QUERY_STRING_NAME     = 'token'
    # JSON 輸出設定（中文不轉義、鍵排序）在 app/__init__.py 的 app.json（Flask 2.3+）


class ProductionConfig(BasicConfig):
    DB_SERVER = '192.168.19.32'


class DevelopmentConfig(BasicConfig):
    DB_SERVER = 'localhost'


class TestingConfig(BasicConfig):
    """測試

    Args:
        BasicConfig (_type_): _description_
    """
    TESTING = False
    DEBUG = False
    DB_SERVER = 'localhost'
    DATABASE_URI = 'sqlite:///:memory:'
