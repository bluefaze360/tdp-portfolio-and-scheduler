
# DB Schema config
from flask_migrate import Migrate

# DB setup
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
migrate = Migrate()
