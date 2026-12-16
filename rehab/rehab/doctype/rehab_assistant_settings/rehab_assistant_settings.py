import frappe
from frappe.model.document import Document


class RehabAssistantSettings(Document):
    def validate(self):
        if self.enable_ai and not (self.model_name and self.llm_base_url):
            frappe.throw("请填写兼容接口地址和模型名称后再启用。")
