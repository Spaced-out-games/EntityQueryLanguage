"""M3 template: adapt this to YOUR grammar, source and token categories."""

from config import NEGATIVES, POSITIVES, SPLITTER
from ESL_AST_Transformer import ESLTransformer
from ESL_Parser import create_parser, demo_driver

msg = "For the sake of development simplicity, inspect_tokens functionality has been integrated into frontend.demo_driver. It lists source, then tokens, then parse tree then AST."

print(msg)

demo_driver(create_parser(), ESLTransformer(), POSITIVES, NEGATIVES, SPLITTER)
