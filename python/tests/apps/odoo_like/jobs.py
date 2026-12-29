import logging

from odoo.addons.base.models.ir_cron import ir_cron

logging.basicConfig(level=logging.INFO)
ir_cron._process_jobs("shop")
