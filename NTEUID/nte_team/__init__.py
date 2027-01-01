from gsuid_core.sv import SV
from gsuid_core.bot import Bot
from gsuid_core.models import Event

from .team_service import run_team
from ..utils.constants import COMMAND_NAME_PATTERN
from ..utils.regex_utils import get_regex_dict

sv_nte_team = SV("nte配队推荐")


_TEAM_PATTERN = rf"^(?P<char_name>{COMMAND_NAME_PATTERN})(配队推荐|配队)$"


@sv_nte_team.on_regex(_TEAM_PATTERN, block=True)
async def nte_team_rec(bot: Bot, ev: Event):
    groups = get_regex_dict(ev, _TEAM_PATTERN)
    await run_team(bot, ev, groups["char_name"])
