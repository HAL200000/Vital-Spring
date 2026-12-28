"""ms-swift SFT entry with parameter, label and round-trip acceptance records."""
import hashlib
import json
import sys
import time
import types
from itertools import groupby
from pathlib import Path

import torch
from peft import PeftModel, get_peft_model_state_dict
from transformers import TrainerCallback
from swift.arguments import SftArguments
from swift.pipelines import SwiftSft


def tensor_hash(t):
    return hashlib.sha256(t.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()).hexdigest()


class AuditCallback(TrainerCallback):
    def __init__(self, report, save):
        self.report, self.save = report, save

    def on_train_begin(self, args, state, control, model=None, optimizer=None, **kwargs):
        names = {id(p): n for n, p in model.named_parameters() if p.requires_grad}
        seen = []
        groups = []
        for g in optimizer.param_groups:
            members = [names[id(p)] for p in g['params']]
            seen.extend(id(p) for p in g['params'])
            groups.append({'lr': g.get('initial_lr', g['lr']), 'weight_decay': g['weight_decay'], 'parameters': members})
        assert len(seen) == len(set(seen)) == len(names) and set(seen) == set(names)
        for g in groups:
            for name in g['parameters']:
                target = 5e-6 if '.modules_to_save.' in name else (1e-5 if '.visual.' in name else args.learning_rate)
                assert abs(g['lr'] - target) < 1e-12, (name, g['lr'], target)
        assert not optimizer.state, 'New-stage optimizer should begin without moments.'
        self.report.update(optimizer_groups=groups, start_step=state.global_step, fresh_optimizer=True)
        self.save()


class Round2Sft(SwiftSft):
    def _prepare_model_tokenizer(self, **kwargs):
        super()._prepare_model_tokenizer(**kwargs)
        # Cast before PEFT loads a previous-stage adapter, preserving saved FP32 connector updates.
        for name in self.args.modules_to_save:
            self.model.get_submodule(name).float()

    def train(self, trainer):
        dest = Path(trainer.args.output_dir)
        dest.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        report = {'status': 'running', 'framework': 'ms-swift', 'scientific_run': self.args.max_steps != 2}
        def save():
            (dest / 'acceptance.json').write_text(json.dumps(report, indent=2), 'utf-8')
        expected = sum(1 for p in self.args.dataset for _ in open(p, encoding='utf-8'))
        assert len(trainer.train_dataset) == expected, (len(trainer.train_dataset), expected)
        report['training_rows'] = expected
        label_audit = []
        raw = [json.loads(x) for p in self.args.dataset for x in open(p, encoding='utf-8')]
        for i, row in enumerate(raw[:4]):
            encoded = self.template.encode(row)
            ids, labels = encoded['input_ids'], encoded['labels']
            supervised = [j for j, x in enumerate(labels) if x != -100]
            assert supervised and all(labels[j] == ids[j] for j in supervised)
            decoded = self.tokenizer.decode([labels[j] for j in supervised])
            assert row['messages'][-1]['content'] in decoded
            assert '<|im_end|>' in decoded
            assert all(x == -100 for x in labels[:supervised[0]])
            assert all(labels[j] == -100 for j, token in enumerate(ids) if token == 151655)
            label_audit.append({'index': i, 'tokens': len(ids), 'supervised': len(supervised),
                                'first_supervised': supervised[0], 'decoded_supervision': decoded,
                                'image_grid_thw': encoded['image_grid_thw'].tolist()})
        (dest / 'label_audit.json').write_text(json.dumps(label_audit, ensure_ascii=False, indent=2), 'utf-8')
        # Match PEFT's FP32 LoRA master weights for directly trained connectors.
        # BF16 autocast still controls forward computation; small optimizer updates remain representable.
        for n, p in trainer.model.named_parameters():
            if p.requires_grad and '.modules_to_save.' in n:
                p.data = p.data.float()
        trainable = [{'name': n, 'shape': list(p.shape), 'numel': p.numel(), 'dtype': str(p.dtype)}
                     for n, p in trainer.model.named_parameters() if p.requires_grad]
        assert all('.lora_' in p['name'] or '.modules_to_save.' in p['name'] for p in trainable)
        (dest / 'trainable_parameters.json').write_text(json.dumps(trainable, indent=2), 'utf-8')
        loras = []
        for n, m in trainer.model.named_modules():
            if hasattr(m, 'lora_A') and 'default' in m.lora_A:
                loras.append({'module': n, 'rank': m.r['default'], 'alpha': m.lora_alpha['default']})
        visual = [m for m in loras if '.visual.' in m['module']]
        if self.args.tuner_type == 'vital_spring_lora':
            assert len(visual) == 16 and all(m['rank'] == m['alpha'] == 16 for m in visual)
            depth = trainer.model.config.vision_config.depth
            assert {int(m['module'].split('.blocks.')[1].split('.')[0]) for m in visual} == set(range(depth - 4, depth))
        else:
            assert not visual
        assert all(m['rank'] == m['alpha'] == self.args.lora_rank for m in loras if '.language_model.' in m['module'])
        report.update(lora_modules=loras, trainable_parameters=sum(p['numel'] for p in trainable))
        before = {k: tensor_hash(v) for k, v in get_peft_model_state_dict(trainer.model).items()}
        if self.args.adapters:
            from safetensors.torch import load_file
            inherited = {k: tensor_hash(v) for k, v in load_file(str(Path(self.args.adapters[0]) / 'adapter_model.safetensors')).items()}
            assert before == inherited, 'Stage transition must preserve all saved adapter and connector weights.'
            report['stage_inheritance_exact'] = True
        trainer.add_callback(AuditCallback(report, save))
        # Keep the framework's loss computation. Record its actual accumulation denominators;
        # report validation loss as summed supervised-token NLL / supervised-token count.
        original_loss = trainer.compute_loss
        original_loop = trainer.evaluation_loop
        totals = {'nll': 0., 'tokens': 0}
        accumulation = []
        def compute_loss(this, model, inputs, return_outputs=False, num_items_in_batch=None):
            n = int((inputs['labels'][:, 1:] != -100).sum())
            training = model.training
            result = original_loss(model, inputs, return_outputs=return_outputs, num_items_in_batch=num_items_in_batch)
            value = result[0] if return_outputs else result
            if training:
                accumulation.append({'optimizer_step': trainer.state.global_step,
                                     'tokens': n, 'denominator': None if num_items_in_batch is None else int(num_items_in_batch)})
            else:
                totals['nll'] += float(value.detach()) * n
                totals['tokens'] += n
            return result
        def evaluation_loop(this, *args, **kwargs):
            totals.update(nll=0., tokens=0)
            result = original_loop(*args, **kwargs)
            prefix = kwargs.get('metric_key_prefix', 'eval')
            result.metrics[prefix + '_loss_sample_mean'] = result.metrics[prefix + '_loss']
            result.metrics[prefix + '_loss'] = totals['nll'] / totals['tokens']
            result.metrics[prefix + '_supervised_tokens'] = totals['tokens']
            return result
        trainer.compute_loss = types.MethodType(compute_loss, trainer)
        trainer.evaluation_loop = types.MethodType(evaluation_loop, trainer)
        save()
        result = super().train(trainer)
        after = {k: tensor_hash(v) for k, v in get_peft_model_state_dict(trainer.model).items()}
        changed = [k for k in before if before[k] != after[k]]
        report.update(changed_keys=changed, microbatches=accumulation,
                      optimizer_steps=trainer.state.global_step,
                      peak_memory_allocated=torch.cuda.max_memory_allocated(),
                      wall_seconds=time.monotonic() - started)
        assert changed
        if self.args.modules_to_save:
            assert any('.visual.merger.' in k for k in changed)
            assert all(any(f'.deepstack_merger_list.{i}.' in k for k in changed) for i in range(3))
        if visual:
            assert any('.visual.blocks.' in k for k in changed)
        # Epoch tails may contain fewer microbatches than gradient_accumulation_steps.
        for _, rows in groupby(accumulation, key=lambda r: r['optimizer_step']):
            group = list(rows)
            assert all(r['denominator'] == sum(x['tokens'] for x in group) for r in group), group
        checkpoint = dest / f'checkpoint-{trainer.state.global_step}'
        # unload restores original frozen base and original connector modules; then load the saved adapter.
        base = trainer.model.unload()
        for name in self.args.modules_to_save:
            base.get_submodule(name).float()
        restored = PeftModel.from_pretrained(base, str(checkpoint), is_trainable=True)
        restored_hashes = {k: tensor_hash(v) for k, v in get_peft_model_state_dict(restored).items()}
        assert restored_hashes == after, 'Saved adapter or modules_to_save failed exact reload.'
        report.update(status='passed', saved_weights_exact_reload=True, checkpoint=str(checkpoint))
        save()
        return result


if __name__ == '__main__':
    config = json.loads(Path(sys.argv[1]).read_text('utf-8'))
    Round2Sft(SftArguments(**config)).main()
