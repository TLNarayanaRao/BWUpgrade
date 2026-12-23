#!/bin/bash
find /tibco/B2BShare/KPMG/Outbound/ -depth -name "*Item_*" |
while IFS= read -r file; do
  new_name=$(echo "$file" | sed 's/Item_/ARTMAS_/g')
  mv "$file" "$new_name"
done
