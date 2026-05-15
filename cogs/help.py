import discord
from discord import app_commands
from discord.ext import commands
from constants import SERVER_INVITE, BOT_INVITE, GITHUB_LINK

class HelpView(discord.ui.View):
    def __init__(self, embeds):
        super().__init__(timeout=60)
        self.embeds = embeds

    @discord.ui.button(label="Handle", style=discord.ButtonStyle.primary, emoji="👤")
    async def handle_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.embeds[0])

    @discord.ui.button(label="Match", style=discord.ButtonStyle.primary, emoji="⚔️")
    async def match_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.embeds[1])

    @discord.ui.button(label="Round", style=discord.ButtonStyle.primary, emoji="🎯")
    async def round_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.embeds[2])

    @discord.ui.button(label="Tournament", style=discord.ButtonStyle.primary, emoji="🏆")
    async def tournament_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.embeds[3])

class Help(commands.Cog):
    def __init__(self, client):
        self.client = client
        # In Slash commands, we don't necessarily need to remove the default help, 
        # but it keeps things clean.
        self.client.help_command = None

    def make_help_embeds(self, interaction: discord.Interaction):
        headers = "Information about commands are given below!\n\n"
        
        # Get command groups from the tree
        # Note: Since we are migrating, we pull from the tree
        content = []
        groups = ['handle', 'match', 'round', 'tournament']
        
        for group_name in groups:
            desc = f"**{group_name.capitalize()} Commands**\n"
            # Attempt to find the group in the app_command tree
            group = self.client.tree.get_command(group_name)
            if group and isinstance(group, app_commands.Group):
                for cmd in group.commands:
                    desc += f"`/{group_name} {cmd.name}`: {cmd.description}\n"
            else:
                desc += "*Commands for this category are still being migrated to slash...*\n"
            content.append(desc)

        embeds = []
        for i, desc in enumerate(content):
            embed = discord.Embed(title="Lockout Bot Help", description=headers + desc, color=discord.Color.dark_magenta())
            embed.set_author(name="NJACK CP Division", icon_url=interaction.user.display_avatar.url)
            embed.set_footer(text=f"Page {i+1} of 4 • Use / for all commands")
            embed.add_field(name="Resources", value=f"[GitHub]({GITHUB_LINK}) | [Invite]({BOT_INVITE}) | [Support]({SERVER_INVITE})")
            embeds.append(embed)
        return embeds

    @app_commands.command(name="help", description="Shows information about all lockout commands")
    @app_commands.describe(command="Specific command to get info on")
    async def help(self, interaction: discord.Interaction, command: str = None):
        if command is None:
            embeds = self.make_help_embeds(interaction)
            view = HelpView(embeds)
            await interaction.response.send_message(embed=embeds[0], view=view)
        else:
            # Logic for searching a specific command
            cmd_obj = self.client.tree.get_command(command.split()[0])
            if cmd_obj:
                embed = discord.Embed(title=f"Info: /{command}", color=discord.Color.blue())
                embed.description = cmd_obj.description or "No description provided."
                await interaction.response.send_message(embed=embed)
            else:
                await interaction.response.send_message(f"Command `{command}` not found.", ephemeral=True)

async def setup(client):
    await client.add_cog(Help(client))