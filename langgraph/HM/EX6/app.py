"""Local manager UI entry point."""
import os
os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from inventory_agent.service import InventoryService
from inventory_agent.graph import build_graph, open_checkpoint, close_checkpoint, model_options
from inventory_agent.tools import model_tools
from inventory_agent.ui import build_ui


def main():
    load_dotenv()
    service = InventoryService.from_environment()
    model_name = os.environ['OPENAI_MODEL']
    connection, saver = open_checkpoint(os.environ['SUPABASE_DB_URI'], os.environ['SUPABASE_URL'])
    try:
        graph = build_graph(ChatOpenAI(model=model_name, **model_options(model_name)), model_tools(service), saver)
        build_ui(graph, service, model_name).launch(server_name='127.0.0.1', share=False)
    finally:
        close_checkpoint(connection)


if __name__ == '__main__':
    main()
