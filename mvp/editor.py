import sys
from .store import db

with db() as run:
    login = sys.argv[1].lower()
    row = run("SELECT digest FROM member WHERE login=?",login).fetchone()
    if not row:
        sys.exit("Сначала зарегистрируйтесь")
    print(login+":"+row[0][:32])
