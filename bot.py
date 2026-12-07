
import os
import sqlite3
import asyncio
from threading import Thread

import discord
from discord.ext import commands
from discord import app_commands
from flask import Flask, jsonify

# ==================================================
# CONFIGURATION
# ==================================================

TOKEN = os.getenv("DISCORD_TOKEN")

GCASH = "09461582601"
GOTYME = "09461582601"
LOAD = "09461582601 (TNT NET)"

DB_PATH = os.getenv("DB_PATH", "vantrex_bot.db")

os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)

# ==================================================
# DATABASE
# ==================================================

db = sqlite3.connect(DB_PATH)

db.execute("""
CREATE TABLE IF NOT EXISTS vouches (
    user_id INTEGER PRIMARY KEY,
    total INTEGER NOT NULL DEFAULT 0
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS ticket_types (
    name TEXT PRIMARY KEY,
    description TEXT NOT NULL
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS queues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    items TEXT NOT NULL,
    amount TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Processing'
)
""")

db.commit()


# ==================================================
# FLASK WEB SERVICE
# ==================================================

app = Flask(__name__)


@app.route("/")
def home():
    return """
    <html>
    <head>
        <title>VANTREX BOT</title>
        <style>
            body {
                background: #101010;
                color: white;
                font-family: Arial;
                text-align: center;
                padding-top: 100px;
            }
            h1 { color: #d6ad55; }
            .status {
                display: inline-block;
                padding: 12px 25px;
                background: #183b29;
                color: #55e69a;
                border-radius: 30px;
            }
        </style>
    </head>
    <body>
        <h1>VANTREX BOT</h1>
        <p>Discord Bot Web Service</p>
        <div class="status">WEB SERVICE ONLINE</div>
    </body>
    </html>
    """, 200


@app.route("/health")
def health():
    return jsonify({
        "status": "online",
        "bot": str(bot.user) if bot.is_ready() else "connecting"
    }), 200


def start_web():
    port = int(os.environ.get("PORT", 10000))

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=False
    )


# ==================================================
# BOT SETUP
# ==================================================

intents = discord.Intents.default()


class VantrexBot(commands.Bot):

    async def setup_hook(self):

        # Restore ticket dropdown
        ticket_view = TicketView()

        if ticket_view.children:
            self.add_view(ticket_view)

        # Restore queue dropdowns
        rows = db.execute(
            "SELECT id, status FROM queues"
        ).fetchall()

        for queue_id, status in rows:
            self.add_view(
                QueueView(queue_id, status)
            )

        # Synchronize slash commands
        synced = await self.tree.sync()

        print(f"Successfully synced {len(synced)} slash commands.")


bot = VantrexBot(
    command_prefix="!",
    intents=intents
)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")
    print("VANTREX DISCORD BOT ONLINE")


# ==================================================
# ADMIN CHECK
# ==================================================

def is_admin(interaction):

    return (
        interaction.guild is not None
        and interaction.user.guild_permissions.administrator
    )


async def admin_required(interaction):

    if not is_admin(interaction):

        await interaction.response.send_message(
            "Administrator permission required.",
            ephemeral=True
        )

        return False

    return True


# ==================================================
# VOUCH SYSTEM
# ==================================================

@bot.tree.command(
    name="vouch",
    description="Vouch for another member"
)
@app_commands.describe(
    user="Select the member you want to vouch for"
)
async def vouch(
    interaction: discord.Interaction,
    user: discord.Member
):

    if user.id == interaction.user.id or user.bot:

        await interaction.response.send_message(
            "You cannot vouch for yourself or a bot.",
            ephemeral=True
        )

        return

    db.execute("""
        INSERT INTO vouches (user_id, total)
        VALUES (?, 1)
        ON CONFLICT(user_id)
        DO UPDATE SET total = total + 1
    """, (user.id,))

    db.commit()

    total = db.execute(
        "SELECT total FROM vouches WHERE user_id = ?",
        (user.id,)
    ).fetchone()[0]

    embed = discord.Embed(
        description=(
            f"{user.mention} you have **{total}** vouches!\n\n"
            "Please use `/vouch` to vouch a user."
        ),
        color=discord.Color.gold()
    )

    embed.set_footer(
        text=f"Vouched by {interaction.user}"
    )

    await interaction.response.send_message(
        embed=embed
    )


# ==================================================
# CUSTOM MESSAGE COMMAND
# ==================================================

@bot.tree.command(
    name="msg",
    description="Send a custom embed message"
)
@app_commands.describe(
    title="Embed title",
    description="Embed description"
)
async def msg(
    interaction: discord.Interaction,
    title: str,
    description: str
):

    if not await admin_required(interaction):
        return

    embed = discord.Embed(
        title=title,
        description=description,
        color=discord.Color.gold()
    )

    embed.set_footer(text="VANTREX")

    await interaction.response.send_message(
        "Embed sent.",
        ephemeral=True
    )

    await interaction.channel.send(
        embed=embed
    )


# ==================================================
# QUEUE SYSTEM
# ==================================================

class QueueSelect(discord.ui.Select):

    def __init__(self, queue_id, status="Processing"):

        self.queue_id = queue_id

        super().__init__(
            placeholder="Update order status",
            custom_id=f"queue_status_{queue_id}",
            min_values=1,
            max_values=1,
            disabled=(status == "Delivered"),
            options=[
                discord.SelectOption(
                    label="Processing",
                    value="Processing",
                    emoji="⏳"
                ),
                discord.SelectOption(
                    label="Delivered",
                    value="Delivered",
                    emoji="✅"
                )
            ]
        )

    async def callback(self, interaction):

        if not is_admin(interaction):

            await interaction.response.send_message(
                "Administrator only.",
                ephemeral=True
            )

            return

        row = db.execute(
            "SELECT status FROM queues WHERE id = ?",
            (self.queue_id,)
        ).fetchone()

        if row is None:

            await interaction.response.send_message(
                "Queue not found.",
                ephemeral=True
            )

            return

        if row[0] == "Delivered":

            await interaction.response.send_message(
                "This order is already Delivered and locked.",
                ephemeral=True
            )

            return

        new_status = self.values[0]

        db.execute(
            "UPDATE queues SET status = ? WHERE id = ?",
            (new_status, self.queue_id)
        )

        db.commit()

        embed = interaction.message.embeds[0]

        embed.set_field_at(
            3,
            name="Status",
            value=f"**{new_status}**",
            inline=False
        )

        if new_status == "Delivered":

            embed.color = discord.Color.green()
            self.disabled = True

        await interaction.response.edit_message(
            embed=embed,
            view=self.view
        )


class QueueView(discord.ui.View):

    def __init__(self, queue_id, status="Processing"):

        super().__init__(timeout=None)

        self.add_item(
            QueueSelect(queue_id, status)
        )


@bot.tree.command(
    name="queue",
    description="Create a customer order queue"
)
@app_commands.describe(
    user="Customer",
    items="Items ordered",
    amount="Order amount"
)
async def queue(
    interaction: discord.Interaction,
    user: discord.Member,
    items: str,
    amount: str
):

    if not await admin_required(interaction):
        return

    cursor = db.execute(
        """
        INSERT INTO queues (user_id, items, amount)
        VALUES (?, ?, ?)
        """,
        (user.id, items, amount)
    )

    db.commit()

    queue_id = cursor.lastrowid

    embed = discord.Embed(
        title="📦 ORDER QUEUE",
        color=discord.Color.gold()
    )

    embed.add_field(
        name="Customer",
        value=user.mention,
        inline=False
    )

    embed.add_field(
        name="Items",
        value=items,
        inline=False
    )

    embed.add_field(
        name="Amount",
        value=amount,
        inline=False
    )

    embed.add_field(
        name="Status",
        value="**Processing**",
        inline=False
    )

    embed.set_footer(
        text=f"Queue ID: {queue_id} • VANTREX"
    )

    await interaction.response.send_message(
        "Queue created.",
        ephemeral=True
    )

    await interaction.channel.send(
        embed=embed,
        view=QueueView(queue_id)
    )


# ==================================================
# TICKET SYSTEM
# ==================================================

class TicketSelect(discord.ui.Select):

    def __init__(self):

        rows = db.execute(
            "SELECT name, description FROM ticket_types ORDER BY name"
        ).fetchall()

        options = [
            discord.SelectOption(
                label=name[:100],
                description=description[:100],
                value=name
            )
            for name, description in rows[:25]
        ]

        super().__init__(
            placeholder="Select a ticket category",
            custom_id="vantrex_ticket_select",
            min_values=1,
            max_values=1,
            options=options
        )

    async def callback(self, interaction):

        guild = interaction.guild

        if guild is None:

            await interaction.response.send_message(
                "Use this panel inside a server.",
                ephemeral=True
            )

            return

        category_name = self.values[0]

        username = (
            interaction.user.name.lower()
            .replace(" ", "-")[:30]
        )

        overwrites = {

            guild.default_role:
                discord.PermissionOverwrite(
                    view_channel=False
                ),

            interaction.user:
                discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True
                ),

            guild.me:
                discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    manage_channels=True,
                    read_message_history=True
                )
        }

        try:

            channel = await guild.create_text_channel(
                name=f"ticket-{username}",
                overwrites=overwrites,
                reason=f"Ticket opened: {category_name}"
            )

            embed = discord.Embed(
                title="🎫 VANTREX SUPPORT",
                description=(
                    f"Welcome {interaction.user.mention}!\n\n"
                    f"**Category:** {category_name}\n\n"
                    "Please explain your concern."
                ),
                color=discord.Color.gold()
            )

            await channel.send(
                content=interaction.user.mention,
                embed=embed
            )

            await interaction.response.send_message(
                f"Ticket created: {channel.mention}",
                ephemeral=True
            )

        except discord.Forbidden:

            await interaction.response.send_message(
                "Bot needs Manage Channels permission.",
                ephemeral=True
            )


class TicketView(discord.ui.View):

    def __init__(self):

        super().__init__(timeout=None)

        rows = db.execute(
            "SELECT name FROM ticket_types"
        ).fetchall()

        if rows:
            self.add_item(TicketSelect())


# ==================================================
# /SET TICKET CATEGORY
# ==================================================

@bot.tree.command(
    name="set",
    description="Create a ticket dropdown option"
)
@app_commands.describe(
    name="Ticket category name",
    description="Ticket category description"
)
async def set_ticket(
    interaction: discord.Interaction,
    name: str,
    description: str
):

    if not await admin_required(interaction):
        return

    if len(name) > 100 or len(description) > 100:

        await interaction.response.send_message(
            "Maximum 100 characters for each field.",
            ephemeral=True
        )

        return

    count = db.execute(
        "SELECT COUNT(*) FROM ticket_types"
    ).fetchone()[0]

    exists = db.execute(
        "SELECT 1 FROM ticket_types WHERE name = ?",
        (name,)
    ).fetchone()

    if exists:

        await interaction.response.send_message(
            "This ticket option already exists.",
            ephemeral=True
        )

        return

    if count >= 25:

        await interaction.response.send_message(
            "Maximum of 25 ticket options reached.",
            ephemeral=True
        )

        return

    db.execute(
        """
        INSERT INTO ticket_types (name, description)
        VALUES (?, ?)
        """,
        (name, description)
    )

    db.commit()

    await interaction.response.send_message(
        f"Created **{name}**. Run `/see` to publish the updated panel.",
        ephemeral=True
    )


# ==================================================
# /REMOVE_SET
# ==================================================

@bot.tree.command(
    name="remove_set",
    description="Remove a ticket dropdown option"
)
@app_commands.describe(
    name="Exact ticket category name"
)
async def remove_set(
    interaction: discord.Interaction,
    name: str
):

    if not await admin_required(interaction):
        return

    cursor = db.execute(
        "DELETE FROM ticket_types WHERE name = ?",
        (name,)
    )

    db.commit()

    if cursor.rowcount == 0:

        await interaction.response.send_message(
            "Ticket option not found.",
            ephemeral=True
        )

        return

    await interaction.response.send_message(
        f"Removed **{name}**. Run `/see` to publish the updated panel.",
        ephemeral=True
    )


# ==================================================
# /SEE TICKET PANEL
# ==================================================

@bot.tree.command(
    name="see",
    description="Publish the ticket dropdown panel"
)
async def see(interaction):

    if not await admin_required(interaction):
        return

    rows = db.execute(
        "SELECT name FROM ticket_types"
    ).fetchall()

    if not rows:

        await interaction.response.send_message(
            "No ticket options. Use `/set` first.",
            ephemeral=True
        )

        return

    embed = discord.Embed(
        title="🎫 VANTREX SUPPORT",
        description=(
            "Select a category below to create your private ticket."
        ),
        color=discord.Color.gold()
    )

    await interaction.response.send_message(
        "Ticket panel published.",
        ephemeral=True
    )

    await interaction.channel.send(
        embed=embed,
        view=TicketView()
    )


# ==================================================
# /PAY
# ==================================================

@bot.tree.command(
    name="pay",
    description="Show payment methods"
)
async def pay(interaction):

    embed = discord.Embed(
        title="💳 PAYMENT METHODS",
        description=(
            f"**GCash**\n`{GCASH}`\n\n"
            f"**GoTyme**\n`{GOTYME}`\n\n"
            f"**Load**\n`{LOAD}`"
        ),
        color=discord.Color.gold()
    )

    embed.set_footer(text="VANTREX PAYMENT")

    await interaction.response.send_message(
        embed=embed
    )


# ==================================================
# START WEB SERVER AND DISCORD BOT
# ==================================================

def main():

    if not TOKEN:
        raise RuntimeError(
            "DISCORD_TOKEN environment variable is missing!"
        )

    web_thread = Thread(
        target=start_web,
        daemon=True
    )

    web_thread.start()

    bot.run(TOKEN)


if __name__ == "__main__":
    main()
