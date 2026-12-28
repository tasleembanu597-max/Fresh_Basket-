import os
os.environ.setdefault('SECRET_KEY','test')
from app import app

def test_home_is_available_without_database():
    app.testing=True
    response=app.test_client().get('/')
    assert response.status_code == 200

def test_login_page():
    app.testing=True
    assert app.test_client().get('/login').status_code == 200
