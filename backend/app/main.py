from fastapi import FastAPI, HTTPException
import json
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import subprocess
import os
from pathlib import Path
import tempfile

app = FastAPI(title="prism-lab-145 API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
WORKSPACE_ROOT = Path(os.environ.get("WORKSPACE_ROOT", "/workspace"))
try:
    WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
except OSError:
    WORKSPACE_ROOT = Path("/tmp/prism_workspace")
    WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)


class ExecuteRequest(BaseModel):
    code: str
    language: str
    timeout: int = 10


class ExecuteResponse(BaseModel):
    stdout: str
    stderr: str
    exit_code: int


class FileNode(BaseModel):
    name: str
    path: str
    is_dir: bool
    size: int = 0
    children: list['FileNode'] = []


class FileContent(BaseModel):
    path: str
    content: str


class FileWriteRequest(BaseModel):
    path: str
    content: str


class FileDeleteRequest(BaseModel):
    path: str


class FileRenameRequest(BaseModel):
    old_path: str
    new_path: str



@app.post("/api/files/rename")
async def rename_file(request: FileRenameRequest):
    """Rename or move file or directory."""
    old_target = validate_path(request.old_path)
    new_target = validate_path(request.new_path)
    if not old_target.exists():
        raise HTTPException(status_code=404, detail="Source path not found")
    if new_target.exists():
        raise HTTPException(status_code=400, detail="Destination path already exists")
    new_target.parent.mkdir(parents=True, exist_ok=True)
    old_target.rename(new_target)
    return {"success": True, "old_path": request.old_path, "new_path": request.new_path}


SUPPORTED_LANGUAGES = {
    "python": {"command": ["python3", "-c"], "extension": ".py"},
    "javascript": {"command": ["node", "-e"], "extension": ".js"},
}


def execute_code(code: str, language: str, timeout: int) -> ExecuteResponse:
    if not code or not code.strip():
        raise HTTPException(status_code=400, detail="Code cannot be empty")

    if language not in SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail=f"Unsupported language: {language}")

    lang_config = SUPPORTED_LANGUAGES[language]
    
    with tempfile.NamedTemporaryFile(mode='w', suffix=lang_config["extension"], delete=False) as f:
        f.write(code)
        temp_path = f.name

    try:
        cmd = lang_config["command"] + [code]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return ExecuteResponse(
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.returncode
        )
    except subprocess.TimeoutExpired:
        return ExecuteResponse(
            stdout="",
            stderr=f"Execution timed out after {timeout} seconds",
            exit_code=-1
        )
    except Exception as e:
        return ExecuteResponse(
            stdout="",
            stderr=str(e),
            exit_code=-1
        )
    finally:
        try:
            os.unlink(temp_path)
        except:
            pass


def validate_path(path: str) -> Path:
    """Resolve and validate path is within workspace."""
    try:
        resolved = (WORKSPACE_ROOT / path).resolve()
        if not str(resolved).startswith(str(WORKSPACE_ROOT.resolve())):
            raise HTTPException(status_code=400, detail="Path traversal not allowed")
        return resolved
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


def build_tree(path: Path, relative_root: Path) -> FileNode:
    """Recursively build file tree."""
    try:
        rel_path = path.relative_to(relative_root)
    except ValueError:
        rel_path = Path(".")
    
    stat = path.stat()
    is_dir = path.is_dir()
    children = []
    
    if is_dir:
        try:
            for child in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if not child.name.startswith('.'):
                    children.append(build_tree(child, relative_root))
        except PermissionError:
            pass
    
    return FileNode(
        name=path.name if path != relative_root else "workspace",
        path=str(rel_path) if path != relative_root else "",
        is_dir=is_dir,
        size=stat.st_size if not is_dir else 0,
        children=children
    )


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "prism-lab-145"}


@app.get("/api/version")
async def version():
    return {"version": "0.1.0", "name": "prism-lab-145"}


@app.post("/api/execute", response_model=ExecuteResponse)
async def execute(request: ExecuteRequest):
    return execute_code(request.code, request.language, request.timeout)


@app.get("/api/files", response_model=FileNode)
async def list_files(path: str = ""):
    """List files and directories in workspace."""
    target = validate_path(path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    return build_tree(target, WORKSPACE_ROOT)


@app.get("/api/files/content", response_model=FileContent)
async def read_file(path: str):
    """Read file content."""
    target = validate_path(path)
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    try:
        content = target.read_text(encoding='utf-8')
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File is not valid UTF-8 text")
    return FileContent(path=path, content=content)


@app.post("/api/files/content", response_model=FileContent)
async def write_file(request: FileWriteRequest):
    """Write file content."""
    target = validate_path(request.path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(request.content, encoding='utf-8')
    return FileContent(path=request.path, content=request.content)


@app.delete("/api/files")
async def delete_file(request: FileDeleteRequest):
    """Delete file or directory."""
    target = validate_path(request.path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return {"success": True, "path": request.path}


@app.post("/api/files/mkdir")
async def create_directory(request: FileDeleteRequest):
    """Create directory."""
    target = validate_path(request.path)
    target.mkdir(parents=True, exist_ok=True)
    return {"success": True, "path": request.path}

# AI Assistant endpoints

class AIChatRequest(BaseModel):
    message: str
    context: str = ""


class AIChatResponse(BaseModel):
    response: str


@app.post("/api/ai/chat", response_model=AIChatResponse)
async def ai_chat(request: AIChatRequest):
    """Handle AI coding assistant chat messages.

    Proxies to LLM API or generates a response based on context.
    Context can include information about open files, etc.
    The context parameter can contain file tree or other workspace state
    to inform the assistant's response.
    """
    message = request.message.lower().strip()

    # Parse context if it's a file tree JSON
    context_summary = ""
    if request.context:
        try:
            context_data = json.loads(request.context)
            # Extract meaningful info from file tree
            def extract_info(node, is_root=True):
                """Recursively extract file/dir info from tree node."""
                info = {'names': [], 'file_count': 0, 'dir_count': 0}
                name = node.get('name', '')
                if is_root:
                    info['names'].append(name)
                    info['dir_count'] = 1
                else:
                    if node.get('children'):
                        info['names'].append(name)
                        info['dir_count'] = 1
                        for child in node.get('children', []):
                            child_info = extract_info(child, False)
                            info['names'].extend(child_info['names'])
                            info['file_count'] += child_info['file_count']
                            info['dir_count'] += child_info['dir_count']
                    else:
                        info['names'].append(name)
                        info['file_count'] = 1
                return info

            if context_data and 'name' in context_data:
                info = extract_info(context_data, is_root=True)
                # Get first 10 meaningful names, skip root workspace if there are other names
                all_names = info['names']
                meaningful_names = [n for n in all_names if n != 'workspace'] or all_names
                meaningful_names = meaningful_names[:10]
                context_summary = ", ".join(meaningful_names)
            else:
                context_summary = request.context
        except (json.JSONDecodeError, TypeError, KeyError):
            context_summary = request.context or "workspace files"
    else:
        # Auto-detect: try to get workspace file tree
        try:
            import subprocess
            result = subprocess.run(
                ["python3", "-c",
                 "import json, sys; from pathlib import Path; "
                 "w = Path('/tmp/writable_workspace'); "
                 "if w.exists(): "
                 "    items = []; "
                 "    for p in sorted(w.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())): "
                 "        if not p.name.startswith('.'): "
                 "            items.append((p.name, 'dir' if p.is_dir() else 'file')); "
                 "    print(json.dumps(items))"],
                capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0 and result.stdout.strip():
                items = json.loads(result.stdout)
                context_summary = ", ".join(f"{t[0]} ({t[1]})" for t in items[:20])
        except Exception:
            context_summary = "workspace files"

    # Simple response generation based on message content
    if "hello" in message or "hi" in message:
        if context_summary:
            response = f"Hello! I'm the AI coding assistant for prism-lab-145. I can see your workspace has: {context_summary}. How can I help you with your code?"
        else:
            response = "Hello! I'm the AI coding assistant for prism-lab-145. How can I help you with your code?"
    elif "file" in message or "code" in message:
        if context_summary:
            response = f"I can help you analyze or modify files in your workspace ({context_summary}). Try asking me to read a specific file, list your workspace, or execute code."
        else:
            response = "I can help you analyze or modify files in your workspace. Try asking me to read a specific file, list your workspace, or execute code."
    elif "execute" in message or "run" in message:
        response = "I can help execute code in supported languages (Python, JavaScript). Please provide the code and specify the language."
    elif "list" in message or "tree" in message:
        if context_summary:
            response = f"I can show you the file tree of your workspace ({context_summary}). Just ask me to list files or view the structure."
        else:
            response = "I can show you the file tree of your workspace or list specific directories. Just ask me to list files or view the structure."
    else:
        if context_summary:
            response = f"I'm the AI coding assistant for prism-lab-145. I can help you with file operations, code execution, and answering questions about your workspace ({context_summary}). What would you like to do?"
        else:
            response = "I'm the AI coding assistant for prism-lab-145. I can help you with file operations, code execution, and answering questions about your workspace. What would you like to do?"

    return AIChatResponse(response=response)
