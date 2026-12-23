"""awl's own adapter (arena/harbor/awl_agent.py) with the public local model board's preparation of the task."""
from arena.harbor.awl_agent import Awl as AwlAgent

import board_setup


class Awl(board_setup.NoHistory, AwlAgent):
    pass
