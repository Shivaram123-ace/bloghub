import io

from app import app, db, OTP, User


def test_guest_and_auth_flow():
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://")
    with app.app_context():
        db.drop_all()
        db.create_all()

    client = app.test_client()
    response = client.get("/")
    assert response.status_code == 200

    response = client.post("/register", data={
        "full_name": "Test Writer",
        "username": "writer",
        "email": "writer@example.com",
        "password": "password123",
        "confirm_password": "password123",
    })
    assert response.status_code == 302

    response = client.post("/post", data={"body": "A first BlogHub post."}, follow_redirects=True)
    assert response.status_code == 200
    assert b"A first BlogHub post." in response.data

    response = client.get("/explore")
    assert response.status_code == 200

    response = client.post("/otp", data={"email": "writer@example.com"}, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        otp = OTP.query.filter_by(email="writer@example.com", used=False).first()
        assert otp is not None


def test_profile_conversation_and_logout():
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://")
    with app.app_context():
        db.drop_all()
        db.create_all()
        first = User(full_name="First User", username="first", email="first@example.com")
        first.set_password("password123")
        second = User(full_name="Second User", username="second", email="second@example.com")
        second.set_password("password123")
        db.session.add_all((first, second))
        db.session.commit()

    client = app.test_client()
    client.post("/login", data={"identity": "first", "password": "password123"})
    assert client.get("/u/second").status_code == 200
    assert client.post("/u/second/follow").status_code == 302
    assert client.get("/messages/2").status_code == 200
    assert client.get("/logout").status_code == 302
