from fasthtml.common import *
from monsterui.all import *
from redshift.database import Redshift, SSLMODES

__all__ = ['mk_db_frm']

# Show only the fields for the chosen auth mode. Few texts, maximum
# comprehension: password mode looks exactly as before; IAM mode
# swaps username/password for cluster/workgroup + region.
_AUTH_JS = """
function rsAuthMode(){
  var iam=document.getElementById('auth_mode').value==='iam';
  document.getElementById('password-fields').style.display=iam?'none':'';
  document.getElementById('iam-fields').style.display=iam?'':'none';
}
document.addEventListener('DOMContentLoaded',rsAuthMode);
"""


def mk_db_frm(rs: Redshift = None):
    db_frm = Form(
                Card(
                    LabelInput('Host', id='host',
                               placeholder='Database Host'),
                    LabelInput('Port', id='port',
                               placeholder='Database Port'),
                    LabelInput('Database', id='name',
                               placeholder='Database Name'),
                    LabelSelect(
                        Option('Password', value='password'),
                        Option('IAM (no password)', value='iam'),
                        label='Authentication', id='auth_mode',
                        onchange='rsAuthMode()'),
                    Div(
                        LabelInput('Username', id='user',
                                   placeholder='Username'),
                        LabelInput('Password', id='pwd', type='password',
                                   placeholder='Password'),
                        id='password-fields'),
                    Div(
                        LabelInput(
                            'Cluster identifier (provisioned)',
                            id='cluster_id',
                            placeholder='my-cluster'),
                        LabelInput(
                            'Workgroup name (Serverless)',
                            id='workgroup_name',
                            placeholder='my-workgroup'),
                        P('Fill one of the two.',
                          cls=TextPresets.muted_sm),
                        LabelInput('AWS region', id='aws_region',
                                   placeholder='ap-southeast-1'),
                        LabelInput(
                            'DbUser (optional)',
                            id='iam_db_user',
                            placeholder='blank = from IAM identity'),
                        LabelInput(
                            'IAM role to assume (optional)',
                            id='iam_role_arn',
                            placeholder='arn:aws:iam::123456789012:'
                                        'role/rsmate'),
                        LabelInput(
                            'Credential duration, seconds',
                            id='duration_seconds', type='number',
                            placeholder='3600'),
                        Div(
                            Input(type='checkbox', id='auto_create_user',
                                  name='auto_create_user', value='true'),
                            Span(' Auto-create DbUser if missing '
                                 '(provisioned, needs DbUser)'),
                            cls='flex items-center gap-2'),
                        P('Uses the AWS identity of this environment '
                          '(instance/task role, profile, SSO). No '
                          'database password is stored.',
                          cls=TextPresets.muted_sm),
                        id='iam-fields', style='display:none'),
                    LabelSelect(
                        *[Option(mode, value=mode) for mode in SSLMODES],
                        label='SSL Mode', id='sslmode'),
                    P('verify-ca (default) or verify-full for real '
                      'clusters; disable only for a local emulator. '
                      'IAM always uses SSL.',
                      cls=TextPresets.muted_sm),
                    Script(_AUTH_JS),
                    header=(
                        H3('Connect Redshift'),
                        Subtitle('Enter the Redshift connection details'),
                        DividerLine(),
                    ),
                    footer=(Button('Connect', id='btn-connect',
                                   cls=ButtonT.primary),
                            Loading((LoadingT.bars, LoadingT.lg, 'mx-4'),
                                    htmx_indicator=True)
                    ),
                ),
                action='/', method='post',
                hx_disabled_elt='#btn-connect',
                cls='w-full md:w-2/3 lg:w-1/2',
            )
    return fill_form(db_frm, rs or Redshift())
