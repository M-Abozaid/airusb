import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID

CODEOWNERS = []
ls_usb_hid_ns = cg.esphome_ns.namespace("ls_usb_hid")
LsUsbHid = ls_usb_hid_ns.class_("LsUsbHid", cg.Component)

CONF_POLL_INTERVAL_MS = "poll_interval_ms"

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(LsUsbHid),
        cv.Optional(CONF_POLL_INTERVAL_MS, default=10): cv.int_range(min=1, max=255),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_poll_interval_ms(config[CONF_POLL_INTERVAL_MS]))
