.PHONY: help test lint smoke demo clean build install

PY ?= python3
DB ?= buglens-demo.db

help:  ## 显示可用命令
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

test:  ## 跑全部单测
	$(PY) -m unittest discover -s tests -t . -v

lint:  ## 静态检查
	$(PY) -m compileall -q buglens
	$(PY) -m ruff check buglens tests

smoke:  ## 在临时目录运行端到端验收
	$(PY) scripts/smoke-features.py
	$(PY) scripts/check-release.py

demo:  ## 生成独立示例库，保留已有数据
	$(PY) -m buglens --db "$(DB)" demo

clean:  ## 清理产物
	rm -rf __pycache__ */__pycache__ */*/__pycache__ build dist *.egg-info .coverage

build:  ## 构建 wheel
	$(PY) -m pip install --upgrade build
	$(PY) -m build

install:  ## 本地安装
	$(PY) -m pip install -e .
