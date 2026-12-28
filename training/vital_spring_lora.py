"""Round 2 M4: standard PEFT weights with explicit mixed-rank visual targets."""
import re

from peft import LoraConfig, get_peft_model
from swift.tuner_plugin import PeftTuner, tuners_map


class VitalSpringLora(PeftTuner):
    @staticmethod
    def prepare_model(args, model):
        model.requires_grad_(False)
        depth = model.config.vision_config.depth
        last_blocks = set(range(depth - 4, depth))
        language, visual = [], []
        connectors = ['model.visual.merger'] + [
            f'model.visual.deepstack_merger_list.{i}'
            for i in range(len(model.model.visual.deepstack_merger_list))]
        for name, module in model.named_modules():
            if re.fullmatch(r'model\.language_model\.layers\.\d+\.(self_attn\.(q_proj|k_proj|v_proj|o_proj)|mlp\.(gate_proj|up_proj|down_proj))', name):
                language.append(name)
            match = re.fullmatch(r'model\.visual\.blocks\.(\d+)\.(attn\.(qkv|proj)|mlp\.(linear_fc1|linear_fc2))', name)
            if match and int(match[1]) in last_blocks:
                visual.append(name)
        assert len(visual) == 16
        assert len(language) == 7 * model.config.text_config.num_hidden_layers
        config = LoraConfig(task_type='CAUSAL_LM', r=32, lora_alpha=32,
                            target_modules=language + visual,
                            rank_pattern={n: 16 for n in visual},
                            alpha_pattern={n: 16 for n in visual},
                            lora_dropout=0.05, bias='none', modules_to_save=connectors,
                            use_rslora=False, use_dora=False)
        return get_peft_model(model, config)


tuners_map['vital_spring_lora'] = VitalSpringLora
