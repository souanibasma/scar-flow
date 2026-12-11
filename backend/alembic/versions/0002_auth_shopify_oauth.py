"""accounts (roles, Google, password reset), Shopify OAuth connection, unassigned courier"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0c0cf2525fad"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("users", "password_hash", nullable=True)
    op.add_column("users", sa.Column("google_sub", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("role", sa.Text(), nullable=False, server_default="member"))
    op.add_column("users", sa.Column("status", sa.Text(), nullable=False, server_default="active"))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint("uq_users_google_sub", "users", ["google_sub"])
    op.create_check_constraint("ck_role", "users", "role in ('owner', 'member')")
    op.create_check_constraint("ck_status", "users", "status in ('active', 'pending', 'disabled')")
    # the account that existed before this version is the owner
    op.execute("update users set role = 'owner' where id = (select min(id) from users)")
    op.drop_constraint("user_sessions_user_id_fkey", "user_sessions", type_="foreignkey")
    op.create_foreign_key("user_sessions_user_id_fkey", "user_sessions", "users", ["user_id"], ["id"], ondelete="CASCADE")
    op.create_table("password_resets",
                    sa.Column("token_hash", sa.String(64), primary_key=True),
                    sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
                    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("used_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table("shopify_connection",
                    sa.Column("shop", sa.String(255), primary_key=True),
                    sa.Column("secrets", sa.Text(), nullable=False),
                    sa.Column("scope", sa.Text(), nullable=False, server_default=""),
                    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
                    sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=True),
                    sa.Column("connected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.add_column("delivery_companies", sa.Column("placeholder", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("delivery_companies", "placeholder")
    op.drop_table("shopify_connection")
    op.drop_table("password_resets")
    for c in ("ck_status", "ck_role"):
        op.drop_constraint(c, "users", type_="check")
    op.drop_constraint("uq_users_google_sub", "users", type_="unique")
    for c in ("last_login_at", "status", "role", "google_sub"):
        op.drop_column("users", c)
