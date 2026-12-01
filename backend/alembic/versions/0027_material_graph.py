"""Material forms, selected component versions, and batch execution evidence.

Approved recipes stay legacy; existing drafts require owner approval.
No recipe lines, POS mappings or stock are changed.
"""
from alembic import op
import sqlalchemy as sa

revision = '0027_material_graph'
down_revision = '0026_count_exceptions'
branch_labels = depends_on = None


def upgrade():
    op.add_column('count_exceptions', sa.Column('physical_observation', sa.JSON(), nullable=True))
    op.add_column('items', sa.Column('material_kind', sa.String(30), nullable=False, server_default='unspecified'))
    op.add_column('items', sa.Column('allergen_declaration', sa.JSON(), nullable=True))
    op.add_column('pos_product_mappings', sa.Column('quantity_multiplier', sa.Numeric(18,4), nullable=False, server_default='1'))
    op.add_column('pos_product_mappings', sa.Column('modifier_recipe_ids', sa.JSON(), nullable=False, server_default='{}'))
    op.add_column('recipes', sa.Column('formulation_role', sa.String(20), nullable=False, server_default='legacy'))
    op.add_column('recipes', sa.Column('source_reference', sa.Text(), nullable=True))
    op.add_column('recipes', sa.Column('release_blockers', sa.JSON(), nullable=False, server_default='[]'))
    op.add_column('recipes', sa.Column('co_products', sa.JSON(), nullable=False, server_default='[]'))
    op.add_column('recipes', sa.Column('requires_owner_approval', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE recipes SET requires_owner_approval = TRUE WHERE status = 'draft'")
    if op.get_context().dialect.name == 'sqlite':
        op.execute('ALTER TABLE recipe_lines ADD COLUMN component_recipe_id VARCHAR(36) REFERENCES recipes(id)')
    else:
        op.add_column('recipe_lines', sa.Column('component_recipe_id', sa.String(36), sa.ForeignKey('recipes.id', name='fk_recipe_component_version'), nullable=True))
    op.add_column('production_batches', sa.Column('execution_details', sa.JSON(), nullable=True))
    op.add_column('production_batches', sa.Column('execution_fingerprint', sa.String(64), nullable=True))
    if op.get_context().dialect.name == 'sqlite':
        op.execute('ALTER TABLE production_batches ADD COLUMN reversal_document_id VARCHAR(36) REFERENCES stock_documents(id)')
    else:
        op.add_column('production_batches', sa.Column('reversal_document_id', sa.String(36), sa.ForeignKey('stock_documents.id', name='fk_production_reversal'), nullable=True))
    op.create_table('production_lot_movements',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('batch_id', sa.String(36), sa.ForeignKey('production_batches.id'), nullable=False),
        sa.Column('lot_id', sa.String(36), sa.ForeignKey('inventory_lots.id'), nullable=False),
        sa.Column('location_id', sa.String(36), sa.ForeignKey('locations.id'), nullable=False),
        sa.Column('quantity', sa.Numeric(18,4), nullable=False),
        sa.Column('unit_cost', sa.Numeric(18,4), nullable=False))
    op.create_index('ix_production_lot_movements_batch_id', 'production_lot_movements', ['batch_id'])
    op.create_index('ix_production_lot_movements_lot_id', 'production_lot_movements', ['lot_id'])


def downgrade():
    op.drop_column('count_exceptions', 'physical_observation')
    op.drop_table('production_lot_movements')
    if op.get_context().dialect.name == 'sqlite':
        with op.batch_alter_table('production_batches') as batch:
            batch.drop_column('reversal_document_id')
        with op.batch_alter_table('recipe_lines') as batch:
            batch.drop_column('component_recipe_id')
    else:
        op.drop_constraint('fk_production_reversal', 'production_batches', type_='foreignkey')
        op.drop_column('production_batches', 'reversal_document_id')
        op.drop_constraint('fk_recipe_component_version', 'recipe_lines', type_='foreignkey')
        op.drop_column('recipe_lines', 'component_recipe_id')
    op.drop_column('production_batches', 'execution_fingerprint')
    op.drop_column('production_batches', 'execution_details')
    for name in ['requires_owner_approval','co_products','release_blockers','source_reference','formulation_role']:
        op.drop_column('recipes', name)
    op.drop_column('items', 'material_kind')
    op.drop_column('items', 'allergen_declaration')
    op.drop_column('pos_product_mappings', 'modifier_recipe_ids')
    op.drop_column('pos_product_mappings', 'quantity_multiplier')
