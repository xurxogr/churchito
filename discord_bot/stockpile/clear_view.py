"""Confirm/cancel buttons shown before every stockpile of a guild is deleted."""

import logging
from collections.abc import Awaitable, Callable

import discord

logger = logging.getLogger(__name__)

ConfirmCallback = Callable[[discord.Interaction], Awaitable[None]]


class ClearConfirmView(discord.ui.View):
    """Ephemeral confirmation for the clear command.

    The confirm button runs ``on_confirm`` once; cancelling or letting the
    view time out replaces the question with the cancelled text.
    """

    def __init__(
        self,
        *,
        confirm_label: str,
        cancel_label: str,
        cancelled_text: str,
        on_confirm: ConfirmCallback,
        timeout: float,
    ) -> None:
        """Build the view with its two buttons.

        Args:
            confirm_label (str): Label of the button that deletes everything
            cancel_label (str): Label of the button that cancels
            cancelled_text (str): Text shown when cancelled or timed out
            on_confirm (ConfirmCallback): Runs with the button interaction on confirm
            timeout (float): Seconds the buttons stay usable
        """
        super().__init__(timeout=timeout)
        self._cancelled_text = cancelled_text
        self._on_confirm = on_confirm
        self._answered = False
        # Interaction that posted the question, to edit it on timeout
        self.origin: discord.Interaction | None = None
        self.confirm_button.label = confirm_label
        self.cancel_button.label = cancel_label

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def confirm_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button[ClearConfirmView]
    ) -> None:
        """Confirm button: run the deletion.

        Args:
            interaction (discord.Interaction): Button interaction
            _button (discord.ui.Button): The pressed button
        """
        await self._confirm(interaction)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def cancel_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button[ClearConfirmView]
    ) -> None:
        """Cancel button: keep every stockpile.

        Args:
            interaction (discord.Interaction): Button interaction
            _button (discord.ui.Button): The pressed button
        """
        await self._cancel(interaction)

    def _claim(self) -> bool:
        """Mark the question answered, so a second click does nothing.

        Returns:
            bool: True for the first answer, False afterwards
        """
        if self._answered:
            return False
        self._answered = True
        self.stop()
        return True

    async def _confirm(self, interaction: discord.Interaction) -> None:
        """Run the deletion.

        Args:
            interaction (discord.Interaction): Button interaction
        """
        if self._claim():
            await self._on_confirm(interaction)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        """Replace the question with the cancelled text.

        Args:
            interaction (discord.Interaction): Button interaction
        """
        if self._claim():
            await interaction.response.edit_message(content=self._cancelled_text, view=None)

    async def on_timeout(self) -> None:
        """Replace the unanswered question with the cancelled text."""
        if self._answered or self.origin is None:
            return
        self._answered = True
        try:
            await self.origin.edit_original_response(content=self._cancelled_text, view=None)
        except discord.HTTPException as e:
            logger.debug(f"Could not edit expired stockpile clear confirmation: {e}")
