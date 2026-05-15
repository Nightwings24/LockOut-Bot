import asyncio

from math import ceil
from random import randint
from discord import Embed, Color, Interaction


class Paginator:
    def __init__(self, data, headers, title, per_page=10, info:str=None):
        self.data = data
        self.title = title
        self.per_page = per_page
        self.headers = headers
        self.total_pages = ceil(len(self.data)/self.per_page)
        self.current_page = 1
        self.message = None
        self.info = info
        self.reactions = ["\U000025c0", "\U000025b6"]

    def get_page_elements(self, page_no):
        return self.data[(page_no-1)*self.per_page:page_no*self.per_page]

    def get_page_content(self, page_no):
        elements = self.get_page_elements(page_no)
        if not elements: return "```\nNo data available```"
        
        val = [0]*len(self.headers)
        for i in range(len(val)):
            # Catching empty element cases to prevent max() errors
            column_widths = [len(str(element[i])) for element in elements]
            val[i] = max(max(column_widths) if column_widths else 0, len(self.headers[i]))
            
        content, dashes = "", ""

        for i in range(len(val)):
            content += str(self.headers[i]) + " "*(val[i] - len(str(self.headers[i]))) + " "
            dashes += "-"*val[i] + " "

        content += "\n"+dashes+"\n"

        for i in range(len(elements)):
            for j in range(len(val)):
                content += str(elements[i][j]) + " "*(val[j] - len(str(elements[i][j]))) + " "
            content += "\n"
        return f"```\n{content}```"

    async def paginate(self, destination, client):
        """
        'destination' can now be either 'ctx' (prefix) or 'interaction' (slash)
        """
        embed = Embed(title=self.title, description=self.get_page_content(self.current_page),
                      color=Color(randint(0, 0xFFFFFF)))
        embed.set_footer(text="Page %s out of %s" % (str(self.current_page), str(self.total_pages)))

        # Logic to handle Slash Commands (Interaction) vs Prefix Commands (Ctx)
        if isinstance(destination, Interaction):
            if destination.response.is_done():
                self.message = await destination.followup.send(embed=embed)
            else:
                await destination.response.send_message(embed=embed)
                self.message = await destination.original_response()
            
            if self.info:
                await destination.followup.send(self.info)
        else:
            # Legacy support for prefix commands
            self.message = await destination.channel.send(embed=embed)
            if self.info:
                await destination.channel.send(self.info)

        if self.total_pages <= 1:
            return

        try:
            await self.message.add_reaction(self.reactions[0])
            await self.message.add_reaction(self.reactions[1])
        except Exception:
            # Fail gracefully if bot lacks reaction permissions
            return

        def check(reaction, user):
            return reaction.message.id == self.message.id and reaction.emoji in self.reactions and user != client.user

        while True:
            try:
                reaction, user = await client.wait_for('reaction_add', timeout=60, check=check)
                try:
                    await reaction.remove(user)
                except Exception:
                    pass
                
                if reaction.emoji == self.reactions[0]:
                    self.current_page = self.total_pages if self.current_page == 1 else self.current_page - 1
                else:
                    self.current_page = 1 if self.current_page == self.total_pages else self.current_page + 1

                embed.description = self.get_page_content(self.current_page)
                embed.set_footer(text="Page %s out of %s" % (str(self.current_page), str(self.total_pages)))
                await self.message.edit(embed=embed)
                
            except asyncio.TimeoutError:
                try:
                    await self.message.clear_reactions()
                except Exception:
                    pass
                break