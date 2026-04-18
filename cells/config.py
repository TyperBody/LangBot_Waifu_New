"""ConfigManager - YAML configuration loading with template completion.

Adapted from the original Waifu plugin. Paths are now relative to the plugin directory.
"""

import yaml
import os
import shutil
import logging

logger = logging.getLogger("Waifu.config")

# Plugin root directory
_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ConfigManager:
    def __init__(self, config_name: str, template_name: str, launcher_id: str = ""):
        """Initialize ConfigManager.

        Args:
            config_name: Config file base name (relative to plugin dir, no extension)
            template_name: Template file base name (relative to plugin dir, no extension)
            launcher_id: Optional launcher ID for per-session config overrides
        """
        self.config_name = config_name
        self.config_file = os.path.join(_PLUGIN_DIR, f"{config_name}.yaml")
        self.config_file_id = os.path.join(_PLUGIN_DIR, f"{config_name}_{launcher_id}.yaml")
        self.template_file = os.path.join(_PLUGIN_DIR, f"{template_name}.yaml")
        self.template_data = {}
        self.launcher_id = launcher_id
        self.data = {}

    async def load_config(self, completion: bool = True):
        # Ensure config directory exists
        config_dir = os.path.dirname(self.config_file)
        if config_dir:
            os.makedirs(config_dir, exist_ok=True)

        if not os.path.exists(self.config_file):
            if os.path.exists(self.template_file):
                shutil.copyfile(self.template_file, self.config_file)
                logger.info(f"Config {self.config_file} created from template {self.template_file}")
            else:
                logger.warning(f"Template {self.template_file} not found, cannot create {self.config_file}")
                self.data = {}
                return

        with open(self.config_file, "r", encoding="utf-8") as config_file:
            self.data = yaml.safe_load(config_file) or {}

        if self.launcher_id:
            if not os.path.exists(self.config_file_id) and os.path.exists(self.template_file):
                with open(self.template_file, "r", encoding="utf-8") as template_file:
                    lines = template_file.readlines()
                id_dir = os.path.dirname(self.config_file_id)
                if id_dir:
                    os.makedirs(id_dir, exist_ok=True)
                with open(self.config_file_id, "w", encoding="utf-8") as new_config_file:
                    for line in lines:
                        if line.startswith("# "):
                            new_config_file.write(f"{line}")
                        else:
                            new_config_file.write(f"# {line}")
            if os.path.exists(self.config_file_id):
                with open(self.config_file_id, "r", encoding="utf-8") as new_config_file:
                    new_data = yaml.safe_load(new_config_file)
                    if new_data:
                        self.data.update(new_data)

        if completion:
            await self.complete_config()

    async def complete_config(self):
        updated = False

        if not os.path.exists(self.template_file):
            return

        with open(self.template_file, "r", encoding="utf-8") as template_file:
            self.template_data = yaml.safe_load(template_file) or {}

        for key, value in self.template_data.items():
            if key not in self.data:
                self.data[key] = value
                updated = True

        if updated:
            shutil.copyfile(self.template_file, self.config_file)
            await self.write_config(self.config_file)

    async def write_config(self, file_path: str, key: str = None, value: str = None) -> None:
        with open(file_path, "r", encoding="utf-8") as config_file:
            config_lines = config_file.readlines()

        new_config_lines = []
        for line in config_lines:
            if line.strip():
                line_clean = line.lstrip("#").strip()
                if ":" in line_clean:
                    key_value_comment = line_clean.split("#", 1)
                    key_value = key_value_comment[0].strip()
                    comment = key_value_comment[1].strip() if len(key_value_comment) > 1 else ""

                    config_key = key_value.split(":", 1)[0].strip()
                    if config_key in self.data:
                        config_value = self.data[config_key]
                        if isinstance(config_value, str):
                            formatted_value = f'"{config_value}"'
                        elif isinstance(config_value, bool):
                            formatted_value = "true" if config_value else "false"
                        elif isinstance(config_value, list):
                            formatted_value = str(config_value)
                        else:
                            formatted_value = str(config_value)

                        new_line = f"{config_key}: {formatted_value}"
                        if comment:
                            new_line += f" # {comment}"
                        new_config_lines.append(new_line + "\n")
                    else:
                        new_config_lines.append(line)
                else:
                    new_config_lines.append(line)
            else:
                new_config_lines.append(line)

        with open(file_path, "w", encoding="utf-8") as config_file:
            config_file.writelines(new_config_lines)
