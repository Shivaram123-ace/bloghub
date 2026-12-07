import os
import random
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from urllib.parse import urlparse

from dotenv import load_dotenv
load_dotenv()

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import LoginManager, UserMixin, current_user, login_required, login_user, logout_user
from flask_socketio import SocketIO, emit, join_room
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32).hex()
database_url = os.environ.get("DATABASE_URL") or "sqlite:///bloghub.db"
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)
if database_url.startswith("postgresql://"):
    database_url = database_url.replace("postgresql://", "postgresql+psycopg2://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("RENDER", "").lower() == "true"
app.config["MAIL_SERVER"] = os.environ.get("MAIL_SERVER", "")
app.config["MAIL_PORT"] = int(os.environ.get("MAIL_PORT", "587"))
app.config["MAIL_USE_TLS"] = os.environ.get("MAIL_USE_TLS", "true").lower() in ("1", "true", "yes")
app.config["MAIL_USERNAME"] = os.environ.get("MAIL_USERNAME", "")
app.config["MAIL_PASSWORD"] = os.environ.get("MAIL_PASSWORD", "")
app.config["MAIL_DEFAULT_SENDER"] = os.environ.get("MAIL_DEFAULT_SENDER", "BlogHub <no-reply@bloghub.local>")

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message_category = "warning"
socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")

follows = db.Table(
    "follows",
    db.Column("follower_id", db.Integer, db.ForeignKey("users.id"), primary_key=True),
    db.Column("following_id", db.Integer, db.ForeignKey("users.id"), primary_key=True),
)

likes = db.Table(
    "likes",
    db.Column("user_id", db.Integer, db.ForeignKey("users.id"), primary_key=True),
    db.Column("post_id", db.Integer, db.ForeignKey("posts.id"), primary_key=True),
)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(100), nullable=False)
    bio = db.Column(db.String(240), default="")
    password_hash = db.Column(db.String(256), nullable=False)
    is_verified = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    following = db.relationship(
        "User",
        secondary=follows,
        primaryjoin=id == follows.c.follower_id,
        secondaryjoin=id == follows.c.following_id,
        backref=db.backref("followers", lazy="dynamic"),
        lazy="dynamic",
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Post(db.Model):
    __tablename__ = "posts"
    id = db.Column(db.Integer, primary_key=True)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    author = db.relationship("User", backref=db.backref("posts", lazy="dynamic"))
    liked_by = db.relationship("User", secondary=likes, backref=db.backref("liked_posts", lazy="dynamic"))


class Comment(db.Model):
    __tablename__ = "comments"
    id = db.Column(db.Integer, primary_key=True)
    body = db.Column(db.String(1000), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey("posts.id"), nullable=False)
    author = db.relationship("User", backref="comments")
    post = db.relationship("Post", backref=db.backref("comments", lazy="dynamic", cascade="all, delete-orphan"))


class Conversation(db.Model):
    __tablename__ = "conversations"
    id = db.Column(db.Integer, primary_key=True)
    user1_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    user2_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)


class Message(db.Model):
    __tablename__ = "messages"
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("conversations.id"), nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    body = db.Column(db.String(4000), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    sender = db.relationship("User")


class OTP(db.Model):
    __tablename__ = "otps"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), nullable=False, index=True)
    code = db.Column(db.String(6), nullable=False)
    purpose = db.Column(db.String(20), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used = db.Column(db.Boolean, default=False, nullable=False)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def send_email(to_email, subject, text):
    if not app.config["MAIL_USERNAME"] or not app.config["MAIL_PASSWORD"]:
        app.logger.info("OTP email to %s: %s", to_email, text)
        return False

    msg = EmailMessage()
    msg["From"] = app.config["MAIL_DEFAULT_SENDER"]
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(text)
    context = ssl.create_default_context()
    try:
        with smtplib.SMTP(app.config["MAIL_SERVER"], app.config["MAIL_PORT"], timeout=15) as server:
            if app.config["MAIL_USE_TLS"]:
                server.starttls(context=context)
            server.login(app.config["MAIL_USERNAME"], app.config["MAIL_PASSWORD"])
            server.send_message(msg)
        return True
    except Exception:
        app.logger.exception("Email delivery failed")
        return False


def safe_next_url():
    target = request.args.get("next")
    if not target:
        return None
    parsed = urlparse(target)
    return target if not parsed.scheme and not parsed.netloc else None


def get_or_create_conversation(first_id, second_id):
    low, high = sorted((first_id, second_id))
    conversation = Conversation.query.filter_by(user1_id=low, user2_id=high).first()
    if not conversation:
        conversation = Conversation(user1_id=low, user2_id=high)
        db.session.add(conversation)
        db.session.commit()
    return conversation


with app.app_context():
    db.create_all()


@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("feed"))
    return render_template("welcome.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "BlogHub"}), 200


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("feed"))
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip().lower()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if not all((full_name, username, email, password)):
            flash("Complete every field.", "danger")
        elif len(username) < 3 or not username.replace("_", "").isalnum():
            flash("Username must use 3 or more letters, numbers, or underscores.", "danger")
        elif "@" not in email:
            flash("Enter a valid email address.", "danger")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
        elif password != confirm:
            flash("Passwords do not match.", "danger")
        elif User.query.filter((User.username == username) | (User.email == email)).first():
            flash("Username or email is already registered.", "danger")
        else:
            user = User(full_name=full_name, username=username, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            flash("Welcome to BlogHub!", "success")
            return redirect(url_for("feed"))
    return render_template("auth/register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("feed"))
    if request.method == "POST":
        identity = request.form.get("identity", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter((User.username == identity) | (User.email == identity)).first()
        if user and user.check_password(password):
            login_user(user, remember=True)
            return redirect(safe_next_url() or url_for("feed"))
        flash("Invalid username/email or password.", "danger")
    return render_template("auth/login.html")


@app.route("/otp", methods=["GET", "POST"])
def otp_login():
    if current_user.is_authenticated:
        return redirect(url_for("feed"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        code = request.form.get("code", "").strip()
        user = User.query.filter_by(email=email).first()
        if not code:
            if not user:
                flash("No account exists with that email.", "danger")
                return render_template("auth/otp.html")
            OTP.query.filter_by(email=email, used=False).update({"used": True})
            otp_code = f"{random.randint(100000, 999999)}"
            db.session.add(OTP(email=email, code=otp_code, purpose="login", expires_at=datetime.utcnow() + timedelta(minutes=10)))
            db.session.commit()
            delivered = send_email(email, "Your BlogHub login code", f"Your BlogHub login code is {otp_code}. It expires in 10 minutes.")
            if not delivered:
                flash(f"SMTP is not configured. Development OTP: {otp_code}", "warning")
            else:
                flash("We sent a 6-digit code to your email.", "success")
            return render_template("auth/otp.html", email=email)

        otp = OTP.query.filter_by(email=email, code=code, used=False, purpose="login").first()
        if not otp or otp.expires_at < datetime.utcnow():
            flash("The code is invalid or expired.", "danger")
            return render_template("auth/otp.html", email=email)
        otp.used = True
        db.session.commit()
        login_user(user, remember=True)
        flash("Signed in securely.", "success")
        return redirect(url_for("feed"))
    return render_template("auth/otp.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You are signed out.", "info")
    return redirect(url_for("index"))


@app.route("/feed")
@login_required
def feed():
    following_ids = [u.id for u in current_user.following.all()]
    following_ids.append(current_user.id)
    posts = Post.query.filter(Post.user_id.in_(following_ids)).order_by(Post.created_at.desc()).limit(100).all()
    return render_template("feed.html", posts=posts)


@app.route("/explore")
@login_required
def explore():
    posts = Post.query.order_by(Post.created_at.desc()).limit(100).all()
    people = User.query.filter(User.id != current_user.id).order_by(User.created_at.desc()).limit(30).all()
    return render_template("explore.html", posts=posts, people=people)


@app.route("/post", methods=["POST"])
@login_required
def create_post():
    body = request.form.get("body", "").strip()
    if not body:
        flash("A post cannot be empty.", "danger")
    elif len(body) > 5000:
        flash("Posts are limited to 5000 characters.", "danger")
    else:
        db.session.add(Post(body=body, user_id=current_user.id))
        db.session.commit()
        flash("Post published.", "success")
    return redirect(request.referrer or url_for("feed"))


@app.route("/post/<int:post_id>")
@login_required
def post_detail(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        abort(404)
    comments = post.comments.order_by(Comment.created_at.asc()).all()
    return render_template("post_detail.html", post=post, comments=comments)


@app.route("/post/<int:post_id>/like", methods=["POST"])
@login_required
def like_post(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        abort(404)
    if current_user in post.liked_by:
        post.liked_by.remove(current_user)
    else:
        post.liked_by.append(current_user)
    db.session.commit()
    return jsonify({"liked": current_user in post.liked_by, "count": len(post.liked_by)})


@app.route("/post/<int:post_id>/comment", methods=["POST"])
@login_required
def add_comment(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        abort(404)
    body = request.form.get("body", "").strip()
    if body:
        db.session.add(Comment(body=body[:1000], user_id=current_user.id, post_id=post.id))
        db.session.commit()
    return redirect(url_for("post_detail", post_id=post.id))


@app.route("/post/<int:post_id>/delete", methods=["POST"])
@login_required
def delete_post(post_id):
    post = db.session.get(Post, post_id)
    if not post:
        abort(404)
    if post.user_id != current_user.id:
        abort(403)
    db.session.delete(post)
    db.session.commit()
    return redirect(url_for("profile", username=current_user.username))


@app.route("/u/<username>")
@login_required
def profile(username):
    user = User.query.filter_by(username=username.lower()).first_or_404()
    posts = user.posts.order_by(Post.created_at.desc()).all()
    following = user.following.count()
    followers = user.followers.count()
    return render_template("profile.html", user=user, posts=posts, following=following, followers=followers)


@app.route("/u/<username>/follow", methods=["POST"])
@login_required
def toggle_follow(username):
    user = User.query.filter_by(username=username.lower()).first_or_404()
    if user.id == current_user.id:
        abort(400)
    if current_user.following.filter_by(id=user.id).first():
        current_user.following.remove(user)
    else:
        current_user.following.append(user)
    db.session.commit()
    return redirect(request.referrer or url_for("profile", username=user.username))


@app.route("/messages")
@login_required
def messages():
    conversations = Conversation.query.filter(
        (Conversation.user1_id == current_user.id) | (Conversation.user2_id == current_user.id)
    ).order_by(Conversation.updated_at.desc()).all()
    items = []
    for conversation in conversations:
        other_id = conversation.user2_id if conversation.user1_id == current_user.id else conversation.user1_id
        other = db.session.get(User, other_id)
        latest = Message.query.filter_by(conversation_id=conversation.id).order_by(Message.created_at.desc()).first()
        items.append((conversation, other, latest))
    return render_template("messages.html", conversations=items)


@app.route("/messages/<int:user_id>")
@login_required
def conversation(user_id):
    other = db.session.get(User, user_id)
    if not other or other.id == current_user.id:
        abort(404)
    conversation = get_or_create_conversation(current_user.id, other.id)
    messages = Message.query.filter_by(conversation_id=conversation.id).order_by(Message.created_at.asc()).all()
    return render_template("conversation.html", other=other, conversation=conversation, messages=messages)


@socketio.on("join")
def socket_join(data):
    if current_user.is_authenticated:
        join_room(str(current_user.id))
        if data.get("conversation_id"):
            join_room(str(data["conversation_id"]))


@socketio.on("send_message")
def socket_send_message(data):
    if not current_user.is_authenticated:
        return
    conversation_id = int(data.get("conversation_id", 0))
    body = str(data.get("body", "")).strip()[:4000]
    conversation = db.session.get(Conversation, conversation_id)
    if not conversation or not body:
        return
    if current_user.id not in (conversation.user1_id, conversation.user2_id):
        return
    message = Message(conversation_id=conversation.id, sender_id=current_user.id, body=body)
    conversation.updated_at = datetime.utcnow()
    db.session.add(message)
    db.session.commit()
    emit("new_message", {
        "id": message.id,
        "sender_id": current_user.id,
        "sender_name": current_user.full_name,
        "body": body,
        "created_at": message.created_at.strftime("%H:%M"),
    }, to=str(conversation.id))


@socketio.on("call_offer")
def call_offer(data):
    emit("call_offer", data, to=str(data["recipient"]), include_self=False)


@socketio.on("call_answer")
def call_answer(data):
    emit("call_answer", data, to=str(data["recipient"]), include_self=False)


@socketio.on("ice_candidate")
def ice_candidate(data):
    emit("ice_candidate", data, to=str(data["recipient"]), include_self=False)


@socketio.on("call_end")
def call_end(data):
    emit("call_end", data, to=str(data["recipient"]), include_self=False)


@app.errorhandler(404)
def not_found(error):
    return render_template("errors.html", code=404, title="Page not found"), 404


@app.errorhandler(403)
def forbidden(error):
    return render_template("errors.html", code=403, title="Access denied"), 403


if __name__ == "__main__":
    socketio.run(app, host="127.0.0.1", port=5000, debug=True)
