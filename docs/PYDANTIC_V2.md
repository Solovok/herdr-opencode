# Pydantic V2 Migration Guidelines

## Rule: Always use ConfigDict, never class Config

Pydantic V2 deprecated class-based `Config`. Always use `ConfigDict` instead.

### ❌ WRONG (deprecated):
```python
from pydantic import BaseModel

class MyModel(BaseModel):
    name: str
    
    class Config:
        from_attributes = True
```

### ✅ CORRECT:
```python
from pydantic import BaseModel, ConfigDict

class MyModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    name: str
```

## Common ConfigDict options

```python
ConfigDict(
    from_attributes=True,      # ORM mode (was orm_mode=True)
    populate_by_name=True,      # Allow population by field name (was allow_population_by_field_name)
    str_strip_whitespace=True,  # Strip whitespace from strings
    validate_assignment=True,   # Validate on assignment
    arbitrary_types_allowed=True,  # Allow arbitrary types
)
```

## Pre-commit check

Before committing schemas, verify no class-based Config:

```bash
grep -r "class Config:" src/orchestrator/app/schemas/
# Should return empty
```

## Migration command

Find and fix all occurrences:

```bash
# Find all class Config
grep -r "class Config:" src/

# Check test warnings
pytest tests/ 2>&1 | grep -i "pydantic.*deprecat"
```

## References

- [Pydantic V2 Migration Guide](https://docs.pydantic.dev/latest/migration/)
- Fixed in Phase 8: `src/orchestrator/app/schemas/usage.py`
- Fixed in Phase 9: `src/orchestrator/app/schemas/backends.py`
