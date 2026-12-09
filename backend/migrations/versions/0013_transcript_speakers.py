from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0013'
down_revision: Union[str, None] = '0012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('transcripts', sa.Column('diarization_status', sa.Enum('done', 'disabled', 'failed', name='diarizationstatusenum', native_enum=False, length=64), nullable=False, server_default='disabled'))
    op.add_column('transcripts', sa.Column('diarization_model_name', sa.String(length=255), nullable=True))
    op.add_column('transcripts', sa.Column('diarization_model_revision', sa.String(length=64), nullable=True))
    op.add_column('transcripts', sa.Column('diarization_key', sa.String(length=1024), nullable=True))
    op.add_column('transcripts', sa.Column('speaker_count', sa.Integer(), nullable=False, server_default='0'))
    for column in ('diarization_status', 'speaker_count'):
        op.alter_column('transcripts', column, server_default=None)
    op.add_column('transcript_words', sa.Column('speaker', sa.String(length=16), nullable=True))
    op.create_table('transcript_speakers',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('transcript_id', sa.Uuid(), nullable=False),
    sa.Column('label', sa.String(length=16), nullable=False),
    sa.Column('name', sa.String(length=300), nullable=True),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('word_count', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['transcript_id'], ['transcripts.id'], name=op.f('fk_transcript_speakers_transcript_id_transcripts'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_transcript_speakers')),
    sa.UniqueConstraint('transcript_id', 'label', name=op.f('uq_transcript_speakers_transcript_id'))
    )
    op.create_index(op.f('ix_transcript_speakers_transcript_id'), 'transcript_speakers', ['transcript_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_transcript_speakers_transcript_id'), table_name='transcript_speakers')
    op.drop_table('transcript_speakers')
    op.drop_column('transcript_words', 'speaker')
    op.drop_column('transcripts', 'speaker_count')
    op.drop_column('transcripts', 'diarization_key')
    op.drop_column('transcripts', 'diarization_model_revision')
    op.drop_column('transcripts', 'diarization_model_name')
    op.drop_column('transcripts', 'diarization_status')
