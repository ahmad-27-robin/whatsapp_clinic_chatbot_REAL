
import config
from bot.rag import get_faq_answerer #why not import in the constructor
from bot.appointment_service import AppointmentService
class ClinicAgent:
    "conversation layer , tools from all the logic /rules safely "

    def __init__(self):
        from langchain_core.messages import AIMessage, ChatMessage, ToolMessage, SystemMessage,HumanMessage
        from langchain_core.tools import StructuredTool
        from langchain_openai import ChatOpenAI
        
        from bot.core import get_repository , get_calendar

        if not config.OPENAI_API_KEY:
            raise RuntimeError("ther is no openai key")

        self._AIMessage= AIMessage
        self._HumanMessage=HumanMessage
        self._SystemMessage=SystemMessage
        self._ToolMessage=ToolMessage
        self._repository=get_repository
        self._faq_answer=get_faq_answerer
        self._appointment_service=AppointmentService(self._repository , get_calendar)
        


