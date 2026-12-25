"""Bounded factual corrections before generating voice. Approved audio is never replaced."""
import hashlib
import json

from .director import fingerprint


def repair(plan,decision,evidence,prompt,folder,generate,validate,review):
    if (folder/'narration.wav').exists():
        raise ValueError('A source correction requires review of the existing approved narration')
    checksum=fingerprint({'plan':plan,'evidence':evidence,'prompt':prompt})
    feedback={'invalid_script':plan,'source_alignment':decision}
    for attempt in range(2):
        target=folder/f'script-repair-{attempt+1}.json'
        if target.exists():
            saved=json.loads(target.read_text(encoding='utf-8'))
            if saved.get('input_sha256')!=checksum:
                raise ValueError('Script repair belongs to a different source or brief')
            candidate=saved['candidate']
        else:
            candidate=generate(prompt+'\nCorrect this script using ONLY the supplied evidence. Remove or replace every '
                'unsupported detail identified by the source reviewer; do not expand the evidence. Preserve the Hindi '
                'two-minute format,12 beats and emotional ending. Return the complete corrected JSON. FEEDBACK: '
                +json.dumps(feedback,ensure_ascii=False))
            saved=dict(input_sha256=checksum,candidate=candidate)
            target.write_text(json.dumps(saved,ensure_ascii=False),encoding='utf-8')
        try:
            corrected=validate(candidate)
        except (ValueError,TypeError,KeyError) as exc:
            feedback={'invalid_script':candidate,'validation_error':str(exc)}
            continue
        result=saved.get('source_review')
        if result is None:
            result=review(corrected)
            result.update(script_sha256=hashlib.sha256(corrected['narration'].encode()).hexdigest(),
                plan_sha256=hashlib.sha256(json.dumps(corrected,sort_keys=True).encode()).hexdigest(),
                evidence_sha256=hashlib.sha256(json.dumps(evidence,sort_keys=True).encode()).hexdigest())
            saved['source_review']=result
            target.write_text(json.dumps(saved,ensure_ascii=False),encoding='utf-8')
        if result.get('verdict')=='pass' and not result.get('unsupported_claims'):
            selection=folder/'script-selection.json'
            temporary=selection.with_suffix('.tmp')
            temporary.write_text(json.dumps({'plan':corrected,'review':result},ensure_ascii=False),encoding='utf-8')
            temporary.replace(selection)
            return corrected,result
        feedback={'invalid_script':corrected,'source_alignment':result}
    raise ValueError('The script still needs source correction after two bounded repairs; voice generation blocked')
