class CommandDispatcher:

    def __init__(self):
        self.commands = {}

    def register(self, name, function):
        self.commands[name] = function

    def execute(self, command):
   
       command = command.strip()
   
   
       if not command:
           return "Введите команду."
   
       parts = command.split(maxsplit=1)
   
       name = parts[0].lower()
       arguments = parts[1] if len(parts) > 1 else ""
   
       function = self.commands.get(name)
   
       if function:
           return function(arguments)
   
       return "Команда не распознана."